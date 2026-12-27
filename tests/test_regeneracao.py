"""Detector de regeração do XLSX: o carimbo diário não cria versão nova.

Os XLSX são sintéticos e mínimos (ZIP montado no teste, sem a planilha real).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import zipfile
import zlib
from pathlib import Path
from typing import Any

import pytest
from quantilica.core.manifests import (
    DownloadManifest,
    manifest_sidecar_path,
    read_manifest_sidecar,
    read_sidecar_verified_at,
    write_manifest_sidecar,
)

from loterias_fetcher.regeneracao import (
    Veredito,
    comparar_xlsx,
    reconciliar,
    versao_vigente,
)

_PROPS = (
    '<?xml version="1.0" encoding="utf-8"?><p:properties xmlns:p="urn:p">'
    '<documentManagement><AtualizadoPeloTimerJobEm xmlns="urn:x">{carimbo}'
    "</AtualizadoPeloTimerJobEm></documentManagement></p:properties>"
)


def _xlsx(
    path: Path,
    *,
    carimbo: str = "2026-12-25T04:01:25+00:00",
    sheet: str | bytes = "<sheet>1 2 3</sheet>",
    props_em: str = "customXml/item3.xml",
    extra: dict[str, str] | None = None,
    props_extra: str = "",
    ordem_invertida: bool = False,
    armazenado: bool = False,
) -> Path:
    membros = {
        "[Content_Types].xml": "<Types/>",
        "xl/workbook.xml": "<workbook/>",
        "xl/worksheets/sheet1.xml": sheet,
        "customXml/item2.xml": "<FormTemplates/>",
        "customXml/itemProps3.xml": "<props/>",
        props_em: _PROPS.format(carimbo=carimbo) + props_extra,
        **(extra or {}),
    }
    itens = list(membros.items())
    if ordem_invertida:
        itens.reverse()
    modo = zipfile.ZIP_STORED if armazenado else zipfile.ZIP_DEFLATED
    with zipfile.ZipFile(path, "w", modo) as zf:
        for nome, conteudo in itens:
            zf.writestr(nome, conteudo)
    return path


def _sidecar(path: Path, *, fetched_at: str = "2026-12-24T05:00:00Z") -> None:
    dados = path.read_bytes()
    write_manifest_sidecar(
        path,
        DownloadManifest(
            source_id="loterias",
            dataset_id="concursos",
            url="https://example.invalid/download?modalidade=Quina",
            fetched_at=fetched_at,
            sha256=hashlib.sha256(dados).hexdigest(),
            size_bytes=len(dados),
            path=str(path),
        ),
    )


def _par(tmp_path: Path, **novo: Any) -> tuple[Path, Path]:
    """A versão vigente (com sidecar) e a recém-baixada (com sidecar)."""
    vigente = _xlsx(
        tmp_path / "quina@20261224.xlsx", carimbo="2026-12-24T04:00:00+00:00"
    )
    _sidecar(vigente)
    novo.setdefault("carimbo", "2026-12-25T04:01:25+00:00")
    baixado = _xlsx(tmp_path / "quina@20261225.xlsx", **novo)
    _sidecar(baixado, fetched_at="2026-12-25T05:00:00Z")
    return vigente, baixado


# -- comparar_xlsx -----------------------------------------------------------


def test_so_o_carimbo_muda_e_igual(tmp_path: Path) -> None:
    vigente, baixado = _par(tmp_path)
    assert vigente.read_bytes() != baixado.read_bytes()
    assert comparar_xlsx(baixado, vigente).veredito is Veredito.IGUAL


def test_ordem_dos_membros_no_zip_nao_conta(tmp_path: Path) -> None:
    vigente, baixado = _par(tmp_path, ordem_invertida=True)
    assert comparar_xlsx(baixado, vigente).veredito is Veredito.IGUAL


def test_carimbo_noutro_item_da_loteca(tmp_path: Path) -> None:
    a = _xlsx(
        tmp_path / "a.xlsx",
        props_em="customXml/item1.xml",
        carimbo="2026-12-01T00:00:00Z",
    )
    b = _xlsx(
        tmp_path / "b.xlsx",
        props_em="customXml/item1.xml",
        carimbo="2026-12-02T09:30:00Z",
    )
    assert comparar_xlsx(b, a).veredito is Veredito.IGUAL


def test_planilha_diferente_e_diferente(tmp_path: Path) -> None:
    vigente, baixado = _par(tmp_path, sheet="<sheet>1 2 3 4</sheet>")
    c = comparar_xlsx(baixado, vigente)
    assert c.veredito is Veredito.DIFERENTE
    assert "xl/worksheets/sheet1.xml" in c.motivo


def test_planilha_do_mesmo_tamanho_e_outro_conteudo_e_diferente(tmp_path: Path) -> None:
    vigente, baixado = _par(tmp_path, sheet="<sheet>3 2 1</sheet>")
    assert comparar_xlsx(baixado, vigente).veredito is Veredito.DIFERENTE


def test_membro_novo_e_diferente(tmp_path: Path) -> None:
    vigente, baixado = _par(tmp_path, extra={"xl/sharedStrings.xml": "<sst/>"})
    c = comparar_xlsx(baixado, vigente)
    assert c.veredito is Veredito.DIFERENTE
    assert "novo xl/sharedStrings.xml" in c.motivo


def test_membro_removido_e_diferente(tmp_path: Path) -> None:
    vigente = _xlsx(tmp_path / "v.xlsx", extra={"xl/sharedStrings.xml": "<sst/>"})
    novo = _xlsx(tmp_path / "n.xlsx")
    assert comparar_xlsx(novo, vigente).veredito is Veredito.DIFERENTE


def test_outro_item_do_customxml_diferente_e_diferente(tmp_path: Path) -> None:
    vigente, baixado = _par(tmp_path, extra={"customXml/item2.xml": "<Outro/>"})
    c = comparar_xlsx(baixado, vigente)
    assert c.veredito is Veredito.DIFERENTE
    assert "customXml/item2.xml" in c.motivo


def test_resto_do_xml_do_item_do_carimbo_conta(tmp_path: Path) -> None:
    vigente, baixado = _par(tmp_path, props_extra="<Novo/>")
    assert comparar_xlsx(baixado, vigente).veredito is Veredito.DIFERENTE


def test_conteudo_do_elemento_que_nao_e_carimbo_conta(tmp_path: Path) -> None:
    vigente, baixado = _par(tmp_path, carimbo="outra coisa qualquer")
    assert comparar_xlsx(baixado, vigente).veredito is Veredito.DIFERENTE


def test_carimbo_em_outro_membro_que_nao_e_item_conta(tmp_path: Path) -> None:
    a = _xlsx(
        tmp_path / "a.xlsx",
        props_em="customXml/itemProps9.xml",
        carimbo="2026-12-01T00:00:00Z",
    )
    b = _xlsx(
        tmp_path / "b.xlsx",
        props_em="customXml/itemProps9.xml",
        carimbo="2026-12-02T00:00:00Z",
    )
    assert comparar_xlsx(b, a).veredito is Veredito.DIFERENTE


def test_arquivo_ilegivel_e_indeterminado(tmp_path: Path) -> None:
    vigente, _ = _par(tmp_path)
    lixo = tmp_path / "lixo.xlsx"
    lixo.write_bytes(b"isto nao e um zip")
    assert comparar_xlsx(lixo, vigente).veredito is Veredito.INDETERMINADO
    assert comparar_xlsx(vigente, lixo).veredito is Veredito.INDETERMINADO
    assert comparar_xlsx(tmp_path / "nao-existe.xlsx", vigente).veredito is (
        Veredito.INDETERMINADO
    )


def test_zip_truncado_e_indeterminado(tmp_path: Path) -> None:
    vigente, baixado = _par(tmp_path)
    baixado.write_bytes(baixado.read_bytes()[:-30])
    assert comparar_xlsx(baixado, vigente).veredito is Veredito.INDETERMINADO


def test_conteudo_corrompido_com_diretorio_igual_e_indeterminado(
    tmp_path: Path,
) -> None:
    """O diretório do ZIP tem os mesmos CRCs, mas os bytes da planilha mudaram."""
    vigente, baixado = _par(tmp_path, armazenado=True)
    dados = baixado.read_bytes()
    assert b"<sheet>1 2 3</sheet>" in dados
    baixado.write_bytes(dados.replace(b"<sheet>1 2 3</sheet>", b"<sheet>1 2 4</sheet>"))
    assert comparar_xlsx(baixado, vigente).veredito is Veredito.INDETERMINADO


def test_zip_vazio_e_indeterminado(tmp_path: Path) -> None:
    vazio = tmp_path / "vazio.xlsx"
    with zipfile.ZipFile(vazio, "w"):
        pass
    assert comparar_xlsx(vazio, vazio).veredito is Veredito.INDETERMINADO


# -- versao_vigente ----------------------------------------------------------


def test_versao_vigente_e_a_de_maior_carimbo_fora_o_proprio(tmp_path: Path) -> None:
    for dia in ("20261223", "20261224", "20261225"):
        _xlsx(tmp_path / f"quina@{dia}.xlsx")
    _xlsx(tmp_path / "megasena@20261226.xlsx")
    assert versao_vigente(tmp_path / "quina@20261225.xlsx") == (
        tmp_path / "quina@20261224.xlsx"
    )
    assert versao_vigente(tmp_path / "quina@20261226.xlsx") == (
        tmp_path / "quina@20261225.xlsx"
    )


def test_versao_vigente_so_com_sidecar_conta(tmp_path: Path) -> None:
    antiga = _xlsx(tmp_path / "quina@20261223.xlsx")
    _sidecar(antiga)
    recente = _xlsx(tmp_path / "quina@20261224.xlsx")
    _sidecar(recente)
    recente.unlink()
    assert versao_vigente(tmp_path / "quina@20261225.xlsx") == recente


def test_versao_vigente_ausente(tmp_path: Path) -> None:
    assert versao_vigente(tmp_path / "quina@20261225.xlsx") is None
    assert versao_vigente(tmp_path / "pasta" / "quina@20261225.xlsx") is None


# -- reconciliar -------------------------------------------------------------

_AGORA = dt.datetime(2026, 12, 25, 5, 1, tzinfo=dt.UTC)


def test_regerada_descarta_o_novo_e_confere_a_vigente(tmp_path: Path) -> None:
    vigente, baixado = _par(tmp_path)
    antes = read_manifest_sidecar(vigente)
    assert antes is not None

    feito = reconciliar(baixado, agora=_AGORA)

    assert feito.status == "regerada" and feito.regerada
    assert feito.mantido == vigente and feito.descartado == baixado
    assert not baixado.exists()
    assert not manifest_sidecar_path(baixado).exists()
    depois = read_manifest_sidecar(vigente)
    assert depois is not None
    assert (depois.sha256, depois.fetched_at, depois.size_bytes) == (
        antes.sha256,
        antes.fetched_at,
        antes.size_bytes,
    )
    assert read_sidecar_verified_at(vigente) == _AGORA
    assert (
        json.loads(manifest_sidecar_path(vigente).read_text())["sha256"] == antes.sha256
    )


def test_planilha_nova_vira_versao_nova(tmp_path: Path) -> None:
    vigente, baixado = _par(tmp_path, sheet="<sheet>mais um sorteio</sheet>")
    feito = reconciliar(baixado, agora=_AGORA)
    assert feito.status == "alterada" and not feito.regerada
    assert feito.mantido == baixado and feito.descartado is None
    assert baixado.exists() and manifest_sidecar_path(baixado).exists()
    assert read_sidecar_verified_at(vigente) is None


def test_primeira_coleta_grava(tmp_path: Path) -> None:
    baixado = _xlsx(tmp_path / "quina@20261225.xlsx")
    _sidecar(baixado)
    feito = reconciliar(baixado)
    assert feito.status == "primeira" and feito.mantido == baixado
    assert baixado.exists()


def test_vigente_so_com_sidecar_nao_descarta(tmp_path: Path) -> None:
    vigente, baixado = _par(tmp_path)
    vigente.unlink()
    assert manifest_sidecar_path(vigente).exists()
    feito = reconciliar(baixado, agora=_AGORA)
    assert feito.status == "indeterminada" and feito.mantido == baixado
    assert baixado.exists() and manifest_sidecar_path(baixado).exists()


def test_vigente_ausente_nao_compara_com_versao_mais_velha(tmp_path: Path) -> None:
    """Sem o arquivo da vigente, uma versão anterior no disco não a substitui."""
    velha = _xlsx(tmp_path / "quina@20261223.xlsx")
    _sidecar(velha)
    vigente, baixado = _par(tmp_path)
    vigente.unlink()
    assert reconciliar(baixado, agora=_AGORA).status == "indeterminada"
    assert baixado.exists()


def test_vigente_sem_sidecar_nao_descarta(tmp_path: Path) -> None:
    vigente, baixado = _par(tmp_path)
    manifest_sidecar_path(vigente).unlink()
    assert reconciliar(baixado, agora=_AGORA).status == "indeterminada"
    assert baixado.exists()


def test_novo_ilegivel_nunca_descarta(tmp_path: Path) -> None:
    vigente, baixado = _par(tmp_path)
    baixado.write_bytes(b"<html>manutencao</html>")
    feito = reconciliar(baixado, agora=_AGORA)
    assert feito.status == "indeterminada" and baixado.exists()
    assert vigente.exists()
    assert read_sidecar_verified_at(vigente) is None


def test_vigente_ilegivel_nunca_descarta(tmp_path: Path) -> None:
    vigente, baixado = _par(tmp_path)
    vigente.write_bytes(b"lixo")
    assert reconciliar(baixado, agora=_AGORA).status == "indeterminada"
    assert baixado.exists()


def test_regeracoes_em_sequencia_mantem_a_primeira(tmp_path: Path) -> None:
    vigente = _xlsx(tmp_path / "quina@20261224.xlsx", carimbo="2026-12-24T04:00:00Z")
    _sidecar(vigente)
    for dia, hora in (("25", "04:01"), ("26", "04:02"), ("27", "04:03")):
        baixado = _xlsx(
            tmp_path / f"quina@202612{dia}.xlsx", carimbo=f"2026-12-{dia}T{hora}:00Z"
        )
        _sidecar(baixado)
        assert reconciliar(baixado, agora=_AGORA).mantido == vigente
    assert sorted(p.name for p in tmp_path.iterdir() if p.suffix == ".xlsx") == [
        "quina@20261224.xlsx"
    ]


# -- sha256 em vez de CRC32 ----------------------------------------------------


def _crc_forcado(prefixo: bytes, alvo: int) -> bytes:
    """Quatro bytes que, depois de ``prefixo``, dão ``crc32 == alvo``."""
    zero = zlib.crc32(prefixo + bytes(4))
    colunas = [
        zlib.crc32(prefixo + (1 << i).to_bytes(4, "little")) ^ zero for i in range(32)
    ]
    base: list[tuple[int, int]] = []  # (vetor reduzido, quais bits de t o compõem)
    for i, coluna in enumerate(colunas):
        vetor, mascara = coluna, 1 << i
        for b, m in base:
            if vetor ^ b < vetor:
                vetor, mascara = vetor ^ b, mascara ^ m
        if vetor:
            base.append((vetor, mascara))
    resto, mascara = alvo ^ zero, 0
    for b, m in base:
        if resto ^ b < resto:
            resto, mascara = resto ^ b, mascara ^ m
    assert resto == 0
    cauda = mascara.to_bytes(4, "little")
    assert zlib.crc32(prefixo + cauda) == alvo
    return cauda


def test_planilhas_de_mesmo_tamanho_e_mesmo_crc_sao_diferentes(
    tmp_path: Path,
) -> None:
    """Só o sha256 separa duas planilhas com o mesmo tamanho e o mesmo CRC32."""
    a = b"<sheet>estimativa 1000000</sheet>"
    prefixo = b"<sheet>estimativa 2000000</sheet>"[: len(a) - 4]
    b = prefixo + _crc_forcado(prefixo, zlib.crc32(a))
    assert a != b and len(a) == len(b) and zlib.crc32(a) == zlib.crc32(b)
    vigente = _xlsx(tmp_path / "v.xlsx", sheet=a)
    baixado = _xlsx(tmp_path / "n.xlsx", sheet=b, carimbo="2026-12-26T04:00:00Z")
    assert comparar_xlsx(baixado, vigente).veredito is Veredito.DIFERENTE


# -- descarte em ordem segura ----------------------------------------------------


def _falhar_unlink(monkeypatch: pytest.MonkeyPatch, termina_em: str) -> None:
    original = Path.unlink

    def unlink(self: Path, missing_ok: bool = False) -> None:
        if self.name.endswith(termina_em):
            raise OSError("disco somente leitura")
        original(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)


def test_sidecar_que_nao_sai_devolve_o_arquivo_e_mantem_o_novo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vigente, baixado = _par(tmp_path)
    _falhar_unlink(monkeypatch, "quina@20261225.xlsx.manifest.json")

    feito = reconciliar(baixado, agora=_AGORA)

    assert feito.status == "indeterminada" and feito.mantido == baixado
    assert baixado.exists() and manifest_sidecar_path(baixado).exists()
    assert not list(tmp_path.glob("*.tmp"))
    monkeypatch.undo()
    # a coleta seguinte não fica refém de um sidecar sem dado
    amanha = _xlsx(tmp_path / "quina@20261226.xlsx", carimbo="2026-12-26T04:00:00Z")
    _sidecar(amanha)
    seguinte = reconciliar(amanha, agora=_AGORA)
    assert seguinte.status == "regerada" and seguinte.mantido == baixado


def test_sidecar_que_nao_sai_e_arquivo_que_nao_volta_avisa(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    vigente, baixado = _par(tmp_path)
    _falhar_unlink(monkeypatch, "quina@20261225.xlsx.manifest.json")
    original = Path.rename

    def rename(self: Path, alvo: Any) -> Path:
        if self.name.endswith(".descartar.tmp"):
            raise OSError("sem permissão")
        return original(self, alvo)

    monkeypatch.setattr(Path, "rename", rename)
    with caplog.at_level(logging.WARNING, logger="loterias_fetcher.regeneracao"):
        feito = reconciliar(baixado, agora=_AGORA)
    assert feito.status == "regerada" and feito.mantido == vigente
    assert any("restos para limpar" in r.message for r in caplog.records)


def test_tmp_que_nao_sai_avisa_e_nao_atrapalha(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    vigente, baixado = _par(tmp_path)
    _falhar_unlink(monkeypatch, ".descartar.tmp")
    with caplog.at_level(logging.WARNING, logger="loterias_fetcher.regeneracao"):
        feito = reconciliar(baixado, agora=_AGORA)
    assert feito.status == "regerada" and feito.mantido == vigente
    assert any("sobrou" in r.message for r in caplog.records)
    assert not baixado.exists() and not manifest_sidecar_path(baixado).exists()
    assert versao_vigente(tmp_path / "quina@20261226.xlsx") == vigente


def test_rename_que_falha_mantem_o_novo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vigente, baixado = _par(tmp_path)

    def rename(self: Path, alvo: Any) -> Path:
        raise OSError("sem permissão")

    monkeypatch.setattr(Path, "rename", rename)
    feito = reconciliar(baixado, agora=_AGORA)
    assert feito.status == "indeterminada" and feito.mantido == baixado
    assert baixado.exists() and manifest_sidecar_path(baixado).exists()


# -- só a versão mais nova pode ser descartada ---------------------------------------


def test_versao_mais_antiga_que_a_vigente_nunca_e_descartada(tmp_path: Path) -> None:
    nova = _xlsx(tmp_path / "quina@20261226.xlsx", carimbo="2026-12-26T04:00:00Z")
    _sidecar(nova)
    antiga = _xlsx(tmp_path / "quina@20261224.xlsx", carimbo="2026-12-24T04:00:00Z")
    _sidecar(antiga)
    feito = reconciliar(antiga, agora=_AGORA)
    assert feito.status == "indeterminada" and feito.mantido == antiga
    assert antiga.exists() and manifest_sidecar_path(antiga).exists()
    assert nova.exists()
    assert read_sidecar_verified_at(nova) is None
