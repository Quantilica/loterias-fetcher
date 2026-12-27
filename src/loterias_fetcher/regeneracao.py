"""Planilha regerada sem mudança de dado: o detector de regeração no fluxo.

A API da Caixa entrega um XLSX por modalidade com o histórico inteiro. O arquivo
é um ZIP, e um dos membros de ``customXml/`` (``item3.xml``; na Loteca,
``item1.xml``) leva o carimbo diário do processo que o regera::

    <AtualizadoPeloTimerJobEm xmlns="...">2026-12-25T04:01:25+00:00
    </AtualizadoPeloTimerJobEm>

A planilha (``xl/worksheets/sheet1.xml``) só muda quando há sorteio novo, mas o
carimbo muda todo dia, e com ele o sha256 do arquivo. O ``download_with_manifest``
só evita uma versão nova quando os bytes são iguais, então cada dia gravava uma
versão do bruto sem dado novo e o lake reconvertia à toa.

Depois de cada download, :func:`reconciliar` compara o arquivo novo com a versão
vigente pelos membros do ZIP (nome, tamanho descomprimido e CRC32), ignorando
apenas o conteúdo do elemento ``AtualizadoPeloTimerJobEm`` dos
``customXml/item<N>.xml``:

* ``regerada``: os membros são os mesmos. O arquivo novo (e o sidecar) é
  descartado, a versão vigente continua (e o lake a pula pelo sha256) e o sidecar
  dela registra a conferência em ``verified_at``, como num download de bytes
  iguais; ``sha256`` e ``fetched_at`` não mudam;
* ``alterada``: algum membro mudou (planilha com sorteio novo, membro novo ou
  removido, outro ``item`` diferente do carimbo). As duas versões ficam lado a lado;
* ``indeterminada``: não dá para afirmar que o dado é o mesmo (versão vigente sem
  o arquivo no disco ou sem sidecar legível, planilha ilegível, ZIP incompleto).
  Nada é descartado: o arquivo novo fica como versão nova;
* ``primeira``: não há versão anterior; o arquivo novo fica.

A regra é estrita de propósito: só o conteúdo desse elemento, e só quando parece
um carimbo de data e hora, é ignorado. O resto do XML dos ``customXml/item*.xml``,
os demais membros (inclusive ``customXml/itemProps*.xml`` e ``docProps``) e a
lista de membros entram na comparação.
"""

from __future__ import annotations

import datetime as dt
import enum
import logging
import re
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

from quantilica.core.lake import file_key
from quantilica.core.manifests import (
    manifest_sidecar_path,
    mark_sidecar_verified,
    read_manifest_sidecar,
)

__all__ = [
    "Comparacao",
    "Reconciliacao",
    "Veredito",
    "assinatura_membros",
    "comparar_xlsx",
    "reconciliar",
    "versao_vigente",
]

logger = logging.getLogger(__name__)

ELEMENTO_CARIMBO = "AtualizadoPeloTimerJobEm"
"""Elemento XML cujo conteúdo é o carimbo diário (só o texto dele é ignorado)."""

_MEMBRO_COM_CARIMBO = re.compile(r"customXml/item\d+\.xml")
"""Os ``item<N>.xml`` do ``customXml``; ``itemProps*.xml`` e ``_rels`` não casam."""

_TAMANHO_MAXIMO_MEMBRO_COM_CARIMBO = 1 << 20
"""Membro maior que 1 MiB não é lido para tirar o carimbo: compara pelo CRC."""

_ELEMENTO = re.compile(
    rb"(<(?:[\w.\-]+:)?" + ELEMENTO_CARIMBO.encode() + rb"(?:\s[^>]*)?>)"
    rb"([^<]*)"
    rb"(</(?:[\w.\-]+:)?" + ELEMENTO_CARIMBO.encode() + rb"\s*>)"
)
_PARECE_CARIMBO = re.compile(
    rb"\s*\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?"
    rb"(?:Z|[+-]\d{2}:?\d{2})?\s*"
)

_CARIMBO_DO_NOME = re.compile(r"@(\d{8})(?:T(\d{6}))?")
_SUFIXO_SIDECAR = ".manifest.json"

Assinatura = tuple[str, int, int]
"""``(nome do membro, tamanho descomprimido, CRC32)``."""


def _sem_carimbo(conteudo: bytes) -> bytes:
    """O XML sem o texto do elemento de carimbo (só se o texto parece um carimbo)."""

    def trocar(achado: re.Match[bytes]) -> bytes:
        if _PARECE_CARIMBO.fullmatch(achado[2]) is None:
            return achado[0]
        return achado[1] + achado[3]

    return _ELEMENTO.sub(trocar, conteudo)


def assinatura_membros(path: Path) -> list[Assinatura]:
    """Os membros do ZIP como ``(nome, tamanho, CRC32)``, ordenados por nome.

    Nos ``customXml/item<N>.xml`` o tamanho e o CRC são os do conteúdo sem o texto
    do elemento ``AtualizadoPeloTimerJobEm``; nos demais, os do próprio ZIP.

    Raises:
        zipfile.BadZipFile: O arquivo não é um ZIP legível (ou um membro falha o CRC).
        ValueError: O ZIP não tem membros ou repete um nome de membro.
        OSError: O arquivo não pôde ser lido.
    """
    with zipfile.ZipFile(path) as zf:
        membros: list[Assinatura] = []
        for info in zf.infolist():
            if info.is_dir():
                continue
            nome = info.filename
            if (
                _MEMBRO_COM_CARIMBO.fullmatch(nome)
                and info.file_size <= _TAMANHO_MAXIMO_MEMBRO_COM_CARIMBO
            ):
                conteudo = _sem_carimbo(zf.read(info))  # confere o CRC ao ler
                membros.append((nome, len(conteudo), zlib.crc32(conteudo)))
            else:
                membros.append((nome, info.file_size, info.CRC))
    if not membros:
        raise ValueError("ZIP sem membros")
    nomes = [m[0] for m in membros]
    if len(set(nomes)) != len(nomes):
        raise ValueError("ZIP com nome de membro repetido")
    return sorted(membros)


class Veredito(enum.StrEnum):
    """Resultado de :func:`comparar_xlsx`."""

    IGUAL = "igual"
    DIFERENTE = "diferente"
    INDETERMINADO = "indeterminado"


@dataclass(frozen=True)
class Comparacao:
    """O veredito de :func:`comparar_xlsx` e o motivo, para o log.

    Attributes:
        veredito: ``IGUAL`` só quando os dois arquivos têm os mesmos membros.
        motivo: Frase curta (membros que diferem, ou a causa de não saber).
    """

    veredito: Veredito
    motivo: str = ""


def comparar_xlsx(novo: Path, anterior: Path) -> Comparacao:
    """Diz se dois XLSX têm o mesmo dado, ignorando só o carimbo de regeração.

    Nunca levanta: qualquer falha ao ler um dos arquivos vira ``INDETERMINADO``
    (e quem chama não descarta nada).
    """
    try:
        do_novo = assinatura_membros(novo)
        do_anterior = assinatura_membros(anterior)
    except Exception as exc:  # noqa: BLE001 - ilegível nunca vira "igual"
        return Comparacao(Veredito.INDETERMINADO, f"ilegível: {exc}")
    if do_novo != do_anterior:
        return Comparacao(Veredito.DIFERENTE, _o_que_difere(do_novo, do_anterior))
    try:
        # Os CRCs vêm do diretório do ZIP: confere que o conteúdo do arquivo novo
        # os cumpre (um download truncado ou corrompido nunca vira "igual").
        with zipfile.ZipFile(novo) as zf:
            ruim = zf.testzip()
    except Exception as exc:  # noqa: BLE001
        return Comparacao(Veredito.INDETERMINADO, f"ilegível: {exc}")
    if ruim is not None:
        return Comparacao(Veredito.INDETERMINADO, f"membro corrompido: {ruim}")
    return Comparacao(Veredito.IGUAL, "mesmos membros fora do carimbo")


def _o_que_difere(novo: list[Assinatura], anterior: list[Assinatura]) -> str:
    a = {n: (t, c) for n, t, c in anterior}
    b = {n: (t, c) for n, t, c in novo}
    mudou = sorted(n for n in a.keys() & b.keys() if a[n] != b[n])
    sumiu = sorted(a.keys() - b.keys())
    surgiu = sorted(b.keys() - a.keys())
    partes = []
    if mudou:
        partes.append("mudou " + ", ".join(mudou))
    if surgiu:
        partes.append("novo " + ", ".join(surgiu))
    if sumiu:
        partes.append("removido " + ", ".join(sumiu))
    return "; ".join(partes)


def _carimbo(nome: str) -> str:
    achado = _CARIMBO_DO_NOME.search(nome)
    return f"{achado[1]}{achado[2] or '000000'}" if achado else ""


def versao_vigente(path: Path) -> Path | None:
    """A versão mais recente do mesmo arquivo lógico, fora o próprio ``path``.

    Conta também a versão que só tem o sidecar (o arquivo foi retirado do disco):
    ela é a vigente, mesmo sem arquivo, e quem chama deve tratá-la como "não sei".
    """
    diretorio = path.parent
    if not diretorio.is_dir():
        return None
    chave = file_key(path.name)
    sufixo = path.suffix.lower()
    candidatos: dict[str, Path] = {}
    for p in diretorio.iterdir():
        nome = p.name
        if nome.endswith(_SUFIXO_SIDECAR):
            nome = nome[: -len(_SUFIXO_SIDECAR)]
        if nome.endswith(".tmp") or Path(nome).suffix.lower() != sufixo:
            continue
        if nome == path.name or file_key(nome) != chave:
            continue
        candidatos[nome] = diretorio / nome
    if not candidatos:
        return None
    return candidatos[max(candidatos, key=_carimbo)]


@dataclass(frozen=True)
class Reconciliacao:
    """Resultado de :func:`reconciliar`.

    Attributes:
        status: ``primeira``, ``regerada``, ``alterada`` ou ``indeterminada``.
        mantido: O arquivo que continua sendo a versão vigente.
        descartado: O bruto regerado que foi removido (só em ``regerada``).
        motivo: Frase curta, para o log.
    """

    status: str
    mantido: Path
    descartado: Path | None = None
    motivo: str = ""

    @property
    def regerada(self) -> bool:
        """O arquivo novo era só uma regeração da versão vigente."""
        return self.status == "regerada"


def reconciliar(
    path: Path,
    *,
    agora: dt.datetime | None = None,
) -> Reconciliacao:
    """Decide se o XLSX recém-baixado é só uma regeração da versão vigente.

    Se for, remove o arquivo e o sidecar novos e anota a conferência no sidecar da
    vigente (``verified_at``). Em qualquer dúvida, o arquivo novo fica.

    Args:
        path: O arquivo recém-baixado (``nome@AAAAMMDD.xlsx``).
        agora: Relógio da conferência (testes); padrão, o instante atual.

    Returns:
        Reconciliacao: O que foi decidido e qual arquivo ficou vigente.
    """
    vigente = versao_vigente(path)
    if vigente is None:
        return Reconciliacao("primeira", path, motivo="sem versão anterior")
    if not vigente.is_file():
        return _fica(path, "indeterminada", f"{vigente.name} sem o arquivo no disco")
    if read_manifest_sidecar(vigente) is None:
        return _fica(path, "indeterminada", f"{vigente.name} sem sidecar legível")

    comparacao = comparar_xlsx(path, vigente)
    if comparacao.veredito is Veredito.DIFERENTE:
        return _fica(path, "alterada", comparacao.motivo)
    if comparacao.veredito is Veredito.INDETERMINADO:
        return _fica(path, "indeterminada", comparacao.motivo)

    try:
        mark_sidecar_verified(vigente, verified_at=agora)
        path.unlink()
        manifest_sidecar_path(path).unlink(missing_ok=True)
    except Exception as exc:  # noqa: BLE001 - na dúvida, o arquivo novo fica
        return _fica(path, "indeterminada", f"não foi possível descartar: {exc}")
    logger.info(
        "%s: regerado sem mudança de dado (%s); mantida a versão %s",
        path.name,
        comparacao.motivo,
        vigente.name,
    )
    return Reconciliacao("regerada", vigente, descartado=path, motivo=comparacao.motivo)


def _fica(path: Path, status: str, motivo: str) -> Reconciliacao:
    logger.info("%s: %s (%s)", path.name, status, motivo)
    return Reconciliacao(status, path, motivo=motivo)
