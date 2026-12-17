"""Universal Hive Parquet Lake converter for loterias-fetcher.

The Parquet is typed (``quantilica.schema_version`` 2). Each dataset (``concursos``,
``rateio``, ``ganhadores_municipio``) has a column contract, packaged as
``contratos/<dataset_id>.columns.toml`` and read by :func:`contrato`. The XLSX and
JSON readers build each row with columns of their own (``concurso``,
``arrecadacao_total``...); the contract gives them the final names and types: the
``DD/MM/AAAA`` date becomes a ``date``, the reais become ``decimal(18,2)``, the
counts ``int32``. A column the contract does not declare is an error.
"""

from __future__ import annotations

import json
import logging
import posixpath
import re
import unicodedata
import zipfile
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any, cast
from xml.etree import ElementTree as ET

try:
    import polars as pl
    from quantilica.analytics.lake import ConvertResult, LakeWriter
    from quantilica.analytics.schema import DataContract
    from quantilica.core.lake import (
        SCHEMA_VERSION,
        DatasetDescriptor,
        composite_file_key,
        partition_types_for,
        select_current,
    )
except ImportError as exc:
    raise ImportError(
        "loterias_fetcher.lake requer o extra 'analysis': "
        "uv add 'loterias-fetcher[analysis]' "
        "--index https://index.quantilica.com/simple/"
    ) from exc

from loterias_fetcher import __version__
from loterias_fetcher.constants import MODALIDADES

logger = logging.getLogger(__name__)

SOURCE_ID = "loterias"
DATASETS = ["concursos", "rateio", "ganhadores_municipio"]

CONTRACTS_PACKAGE = "loterias_fetcher"
CONTRACTS_DIR = "contratos"
CONTRACT_SUFFIX = ".columns.toml"


@cache
def contrato(dataset_id: str) -> DataContract:
    """Return the packaged column contract of ``dataset_id`` (cached).

    The contract is ``contratos/<dataset_id>.columns.toml`` inside the package,
    read through :mod:`importlib.resources` so it also works from a wheel.

    Raises:
        FileNotFoundError: The dataset has no packaged contract.
        ContratoInvalido: The contract breaks the rules of a typed contract.
    """
    resource = (
        resources.files(CONTRACTS_PACKAGE)
        / CONTRACTS_DIR
        / f"{dataset_id}{CONTRACT_SUFFIX}"
    )
    if not resource.is_file():
        raise FileNotFoundError(
            f"sem contrato de colunas empacotado para {dataset_id!r}"
        )
    return DataContract.from_toml(resource.read_text(encoding="utf-8"))


MANIFEST_SUFFIX = ".manifest.json"
"""Sufixo do manifesto lateral que acompanha cada arquivo bruto no acervo."""

CONCURSO_COLUMNS = ("concurso", "extracao")
"""Nomes (normalizados) da coluna do número do concurso; a Loteria Federal
publica o número na coluna ``Extração``."""

MODALIDADES_SEM_DEZENAS = frozenset({"federal", "loteca"})
"""Modalidades cuja planilha não tem colunas de bolas: a Federal publica
bilhetes nas colunas de prêmio e a Loteca, resultados de jogos. Nelas
``dezenas`` fica vazio; nas demais, sem colunas de bolas, o arquivo é erro."""

MAX_DISCARDED_FRACTION = 0.01
"""Fração máxima de linhas do XLSX que podem ser descartadas por número de
concurso ilegível; acima disso o arquivo inteiro é erro (nada é gravado)."""


RATEIO_SCHEMA: dict[str, Any] = {
    "modalidade": pl.Utf8,
    "concurso": pl.Int64,
    "faixa": pl.Int64,
    "descricao_faixa": pl.Utf8,
    "ganhadores": pl.Int64,
    "valor_premio": pl.Float64,
}
GANHADORES_SCHEMA: dict[str, Any] = {
    "modalidade": pl.Utf8,
    "concurso": pl.Int64,
    "posicao": pl.Int64,
    "municipio": pl.Utf8,
    "uf": pl.Utf8,
    "ganhadores": pl.Int64,
}


def _clean_str(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip()


def _norm_col(col_name: str) -> str:
    s = unicodedata.normalize("NFKD", col_name)
    s = s.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_DOC_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def _col_index(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref)
    n = 0
    for ch in letters.group(0) if letters else "A":
        n = n * 26 + ord(ch) - 64
    return n - 1


def _si_text(si: ET.Element) -> str:
    """Texto de um item de sharedStrings (ignora a fonetica ``rPh``)."""
    return "".join(t.text or "" for t in si.iter(f"{_NS}t") if not _in_phonetic(si, t))


def _in_phonetic(si: ET.Element, t: ET.Element) -> bool:
    return any(t in list(ph.iter(f"{_NS}t")) for ph in si.iter(f"{_NS}rPh"))


def _first_sheet_path(zf: zipfile.ZipFile) -> str:
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    sheet = wb.find(f"{_NS}sheets/{_NS}sheet")
    if sheet is None:
        raise ValueError("XLSX sem planilhas")
    rid = sheet.get(_DOC_REL)
    rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    for rel in rels.iter(f"{_REL_NS}Relationship"):
        if rel.get("Id") == rid:
            target = rel.get("Target") or ""
            return (
                target.lstrip("/")
                if target.startswith("/")
                else posixpath.normpath(posixpath.join("xl", target))
            )
    raise ValueError("XLSX: planilha sem relacionamento")


def read_xlsx_as_text(file_path: Path) -> pl.DataFrame:
    """Le a primeira planilha de um XLSX com todas as celulas como texto.

    Alternativa ao ``pl.read_excel`` para quando o calamine rejeita o arquivo (por
    exemplo, celula numerica com ``1.234,56`` ou conteudo nao numerico: ``Parse
    float error: invalid float literal``). O conteudo da celula vai como esta no
    XML, sem converter nada; a regra de conversao fica em ``parse_xlsx_concursos``.
    Com o atributo ``r`` a coluna vem dele (celulas vazias omitidas); sem ele, a
    coluna e a posicao da celula na linha (assim sao as planilhas da Caixa).
    A primeira linha e o cabecalho; nenhuma linha de dados e descartada.
    """
    with zipfile.ZipFile(file_path) as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            shared = [_si_text(si) for si in root.iter(f"{_NS}si")]
        rows: list[dict[int, str | None]] = []
        header_len: int | None = None
        warned = False
        with zf.open(_first_sheet_path(zf)) as fh:
            for _, el in ET.iterparse(fh):
                if el.tag != f"{_NS}row":
                    continue
                cells: dict[int, str | None] = {}
                pos = 0  # coluna da proxima celula quando faltar o atributo r
                sem_r = False
                n_cells = 0
                for c in el.findall(f"{_NS}c"):
                    ref = c.get("r")
                    n_cells += 1
                    sem_r = sem_r or not ref
                    col = _col_index(ref) if ref else pos
                    pos = col + 1
                    kind = c.get("t")
                    v = c.find(f"{_NS}v")
                    if kind == "inlineStr":
                        is_ = c.find(f"{_NS}is")
                        val: str | None = _si_text(is_) if is_ is not None else None
                    elif v is None or v.text is None:
                        val = None
                    elif kind == "s":
                        val = shared[int(v.text)]
                    else:
                        val = v.text
                    cells[col] = val
                if header_len is None:
                    header_len = n_cells
                elif sem_r and n_cells != header_len and not warned:
                    # sem o atributo r nao ha como saber qual celula faltou
                    warned = True
                    logger.warning(
                        "LOTERIAS %s: linha %d sem atributo r tem %d celulas e o "
                        "cabecalho tem %d; colunas lidas pela posicao",
                        file_path.name,
                        len(rows) + 1,
                        n_cells,
                        header_len,
                    )
                rows.append(cells)
                el.clear()
    if not rows:
        return pl.DataFrame()
    width = max((max(r) + 1 for r in rows if r), default=0)
    header = [(rows[0].get(i) or "").strip() or f"column_{i + 1}" for i in range(width)]
    seen: dict[str, int] = {}
    names = []
    for h in header:
        seen[h] = seen.get(h, 0) + 1
        names.append(h if seen[h] == 1 else f"{h}_{seen[h]}")
    data = {n: [r.get(i) for r in rows[1:]] for i, n in enumerate(names)}
    # descarta coluna sem nome no cabecalho e sem nenhum valor (sobra do fallback)
    for i, n in enumerate(names):
        if not (rows[0].get(i) or "").strip() and all(v is None for v in data[n]):
            del data[n]
    return pl.DataFrame(data, schema={n: pl.Utf8 for n in data})


def _read_excel_tolerant(file_path: Path) -> pl.DataFrame:
    """``pl.read_excel`` e, se o calamine rejeitar o arquivo, leitura como texto."""
    try:
        return pl.read_excel(file_path)
    except Exception as exc:
        logger.warning(
            "LOTERIAS %s: leitura padrao falhou (%s); relendo como texto",
            file_path.name,
            exc,
        )
        try:
            return read_xlsx_as_text(file_path)
        except Exception as fallback_exc:
            raise exc from fallback_exc


def parse_xlsx_concursos(
    file_path: Path,
    modalidade: str,
    *,
    discarded: list[str] | None = None,
) -> pl.DataFrame:
    """Parse a Caixa XLSX file into standardized concursos records.

    Raises ``ValueError`` quando o arquivo não tem a coluna do concurso ou, fora
    de :data:`MODALIDADES_SEM_DEZENAS`, as colunas das bolas (a mensagem lista as
    colunas encontradas): gravar com a primeira coluna no lugar do concurso ou
    com ``dezenas`` vazia seria dado errado sem aviso.

    Args:
        file_path: XLSX da modalidade.
        modalidade: Slug da modalidade.
        discarded: Se informada, recebe uma descrição (``linha N: valor``) de cada
            linha descartada por número de concurso ilegível, para quem chama
            contar e decidir; as linhas totalmente vazias não entram.
    """
    df_raw = _read_excel_tolerant(file_path)
    if df_raw.height == 0:
        return pl.DataFrame(
            schema={
                "modalidade": pl.Utf8,
                "concurso": pl.Int64,
                "data_sorteio": pl.Utf8,
                "dezenas": pl.Utf8,
                "arrecadacao_total": pl.Float64,
                "acumulado": pl.Boolean,
                "valor_acumulado": pl.Float64,
                "estimativa_premio": pl.Float64,
            }
        )

    cols_map = {_norm_col(c): c for c in df_raw.columns}

    # Find concurso col
    concurso_col = next(
        (cols_map[name] for name in CONCURSO_COLUMNS if name in cols_map), None
    )
    if concurso_col is None:
        raise ValueError(
            f"{file_path.name}: coluna 'Concurso' (ou 'Extração') não encontrada; "
            f"colunas do arquivo: {df_raw.columns}"
        )

    # Find data col
    data_col = next(
        (cols_map[c] for c in cols_map if "data" in c and "sorteio" in c),
        next((cols_map[c] for c in cols_map if "data" in c), None),
    )

    # Find dezenas / bolas / colunas
    dezena_prefixes = ("bola_", "bola", "coluna_", "dezena_")
    dezena_cols = [
        cols_map[c] for c in cols_map if any(c.startswith(p) for p in dezena_prefixes)
    ]
    if not dezena_cols:
        # Fallback for columns like '1', '2', etc.
        dezena_cols = [
            c
            for c in df_raw.columns
            if re.match(r"^(?:bola|coluna)?\s*\d+$", c.strip(), re.I)
        ]
    if not dezena_cols and modalidade not in MODALIDADES_SEM_DEZENAS:
        raise ValueError(
            f"{file_path.name}: colunas das bolas não encontradas; "
            f"colunas do arquivo: {df_raw.columns}"
        )

    # Arrecadação
    arrecadacao_col = next(
        (cols_map[c] for c in cols_map if "arrecadacao" in c),
        None,
    )

    # Acumulado
    acumulado_col = next(
        (
            cols_map[c]
            for c in cols_map
            if c.startswith("acumulado") and "especial" not in c
        ),
        None,
    )

    # Valor acumulado próximo
    val_acumulado_col = next(
        (
            cols_map[c]
            for c in cols_map
            if "valor_acumulado" in c or "acumulado_proximo" in c
        ),
        None,
    )

    # Estimativa
    estimativa_col = next(
        (cols_map[c] for c in cols_map if "estimativa" in c),
        None,
    )

    rows = []
    for line, row in enumerate(df_raw.iter_rows(named=True), start=2):
        c_val = row.get(concurso_col)
        if c_val is None or str(c_val).strip() == "":
            # linha sem número: só é descarte "silencioso" se estiver toda vazia
            if discarded is not None and any(
                v is not None and str(v).strip() != "" for v in row.values()
            ):
                discarded.append(f"linha {line}: concurso vazio")
            continue
        try:
            concurso_num = int(float(str(c_val).replace(".", "").replace(",", ".")))
        except (ValueError, TypeError, OverflowError):
            if discarded is not None:
                discarded.append(f"linha {line}: concurso {str(c_val).strip()!r}")
            continue

        d_val = _clean_str(row.get(data_col) if data_col else "")
        dezenas = []
        for dcol in dezena_cols:
            v = row.get(dcol)
            if v is not None and str(v).strip() != "":
                dezenas.append(str(v).strip().zfill(2))
        dezenas_str = ", ".join(dezenas)

        def _to_float(v: Any) -> float | None:
            if v is None:
                return None
            s = str(v).strip()
            if not s or s == "-":
                return None
            s = s.replace("R$", "").replace(" ", "").replace(".", "").replace(",", ".")
            try:
                return float(s)
            except ValueError:
                return None

        def _to_bool(v: Any) -> bool:
            if v is None:
                return False
            s = str(v).strip().lower()
            return s in ("sim", "true", "1", "s")

        arr_val = _to_float(row.get(arrecadacao_col)) if arrecadacao_col else None
        acum_val = _to_bool(row.get(acumulado_col)) if acumulado_col else False
        v_acum = _to_float(row.get(val_acumulado_col)) if val_acumulado_col else None
        est_premio = _to_float(row.get(estimativa_col)) if estimativa_col else None

        rows.append(
            {
                "modalidade": modalidade,
                "concurso": concurso_num,
                "data_sorteio": d_val,
                "dezenas": dezenas_str,
                "arrecadacao_total": arr_val,
                "acumulado": acum_val,
                "valor_acumulado": v_acum,
                "estimativa_premio": est_premio,
            }
        )

    if not rows:
        return pl.DataFrame(
            schema={
                "modalidade": pl.Utf8,
                "concurso": pl.Int64,
                "data_sorteio": pl.Utf8,
                "dezenas": pl.Utf8,
                "arrecadacao_total": pl.Float64,
                "acumulado": pl.Boolean,
                "valor_acumulado": pl.Float64,
                "estimativa_premio": pl.Float64,
            }
        )

    return pl.DataFrame(rows)


def _is_absent(value: Any) -> bool:
    """Ausente: ``None`` ou texto vazio/só espaços (zero é um valor, não ausência)."""
    return value is None or (isinstance(value, str) and not value.strip())


def _opt_int(value: Any) -> int | None:
    """``int`` do valor, ou ``None`` se ausente (inclusive ``""``)."""
    return None if _is_absent(value) else int(value)


def _opt_float(value: Any) -> float | None:
    return None if _is_absent(value) else float(value)


def _first_present(item: dict[str, Any], *keys: str) -> Any:
    """Primeiro valor presente entre ``keys`` (``0`` conta como presente)."""
    for key in keys:
        if not _is_absent(item.get(key)):
            return item[key]
    return None


def _opt_str(value: Any, *, upper: bool = False) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text.upper() if upper else text


def parse_json_detalhe(
    file_path: Path, modalidade: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse a contest detail JSON file into rateio and ganhadores records.

    Raises ``ValueError``/``OSError`` for an unreadable file, a JSON that is not an
    object or one without the contest number: the converter counts these as errors
    instead of treating the file as empty.
    """
    with open(file_path, encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, dict):
        raise ValueError(f"{file_path.name}: JSON nao e um objeto")

    concurso = data.get("numero") or data.get("concurso")
    if concurso is None:
        raise ValueError(f"{file_path.name}: sem numero do concurso")

    rateio_rows: list[dict[str, Any]] = []
    lista_rateio = data.get("listaRateioPremio") or []
    for item in lista_rateio:
        if not isinstance(item, dict):
            continue
        # Campo ausente na fonte vira nulo: zero seria um dado inventado.
        rateio_rows.append(
            {
                "modalidade": modalidade,
                "concurso": int(concurso),
                "faixa": _opt_int(_first_present(item, "faixa", "ordem")),
                "descricao_faixa": _opt_str(item.get("descricaoFaixa")),
                "ganhadores": _opt_int(item.get("numeroDeGanhadores")),
                "valor_premio": _opt_float(item.get("valorPremio")),
            }
        )

    ganhadores_rows: list[dict[str, Any]] = []
    lista_ganhadores = data.get("listaMunicipioUFGanhadores") or []
    for item in lista_ganhadores:
        if not isinstance(item, dict):
            continue
        ganhadores_rows.append(
            {
                "modalidade": modalidade,
                "concurso": int(concurso),
                "posicao": item.get("posicao"),
                "municipio": _opt_str(item.get("municipio")),
                "uf": _opt_str(item.get("uf"), upper=True),
                "ganhadores": _opt_int(
                    _first_present(item, "ganhadores", "numeroDeGanhadores")
                ),
            }
        )

    return rateio_rows, ganhadores_rows


def _one_line(exc: BaseException, limit: int = 1500) -> str:
    """The error message on one line, so a cast failure keeps its column and examples.

    The writer's message for a failed cast lists the columns on the lines after the
    first; keeping only the first would hide which column broke.
    """
    parts = [line.strip() for line in str(exc).splitlines() if line.strip()]
    text = " ".join(parts) if parts else repr(exc)
    return text if len(text) <= limit else text[: limit - 1] + "…"


class LoteriasLakeConverter:
    """Universal Hive Lake converter for loterias-fetcher."""

    source_id = SOURCE_ID

    def datasets(self) -> list[str]:
        return list(DATASETS)

    def convert(
        self,
        input_dir: Path,
        lake_dir: Path,
        *,
        datasets: list[str] | None = None,
        force: bool = False,
    ) -> ConvertResult:
        res = ConvertResult()
        target_datasets = set(datasets or DATASETS)

        if not input_dir.is_dir():
            res.errors.append(f"diretório de entrada '{input_dir}' não existe")
            return res

        # Subdiretório ausente é erro quando o dataset foi pedido por nome; sem
        # ``datasets`` (tudo), só quando não há nenhum: um acervo sem os detalhes
        # ainda é convertível.
        wanted = {
            "concursos": input_dir / "concursos",
            "detalhe": input_dir / "detalhe",
        }
        if "concursos" not in target_datasets:
            del wanted["concursos"]
        if not target_datasets & {"rateio", "ganhadores_municipio"}:
            del wanted["detalhe"]
        missing = [d for d in wanted.values() if not d.is_dir()]
        if datasets or len(missing) == len(wanted):
            res.errors.extend(f"diretório '{d}' não existe" for d in missing)

        # 1. Dataset 'concursos' from raw XLSX files
        if "concursos" in target_datasets:
            writer_concursos = LakeWriter(
                lake_dir / SOURCE_ID / "concursos",
                DatasetDescriptor(
                    source_id=SOURCE_ID,
                    dataset_id="concursos",
                    alias="concursos",
                    partition_keys=["modalidade"],
                    partition_types=partition_types_for(["modalidade"]),
                    schema_version=SCHEMA_VERSION,
                ),
                force=force,
            )
            concursos_dir = input_dir / "concursos"
            if concursos_dir.is_dir():
                xlsx_files = list(concursos_dir.glob("*.xlsx"))
                # ``select_current`` devolve o mesmo tipo que recebe; o TypeVar
                # restrito a ``PurePath`` faz o pyright ler ``PurePath``.
                current_files = cast("list[Path]", select_current(xlsx_files))
                for raw_file in current_files:
                    # Stem is like 'megasena@20261101'
                    mod_slug = composite_file_key(raw_file).lower()
                    if mod_slug not in MODALIDADES:
                        logger.warning(
                            "LOTERIAS %s: modalidade %r desconhecida; arquivo ignorado",
                            raw_file.name,
                            mod_slug,
                        )
                        continue
                    try:
                        if not force and writer_concursos.is_current(
                            raw_file,
                            partitions={"modalidade": mod_slug},
                            contract=contrato("concursos"),
                        ):
                            res.skipped += 1
                            continue

                        discarded: list[str] = []
                        df = parse_xlsx_concursos(
                            raw_file, mod_slug, discarded=discarded
                        )
                        if discarded:
                            total = df.height + len(discarded)
                            detail = "; ".join(discarded[:3])
                            if len(discarded) / total > MAX_DISCARDED_FRACTION:
                                raise ValueError(
                                    f"{len(discarded)} de {total} linhas com número "
                                    f"de concurso ilegível (limite "
                                    f"{MAX_DISCARDED_FRACTION:.0%}): {detail}"
                                )
                            logger.warning(
                                "LOTERIAS %s: %d de %d linhas descartadas por "
                                "número de concurso ilegível (%s)",
                                raw_file.name,
                                len(discarded),
                                total,
                                detail,
                            )
                        # ``modalidade`` e a chave de particao: fica no caminho.
                        writer_concursos.write_polars(
                            df.drop("modalidade"),
                            raw_file,
                            partitions={"modalidade": mod_slug},
                            contract=contrato("concursos"),
                            converter=f"loterias-fetcher {__version__}",
                        )
                        res.converted += 1
                    except Exception as exc:
                        res.errors.append(
                            f"Erro em concursos {raw_file.name}: {_one_line(exc)}"
                        )

        # 2. Datasets 'rateio' and 'ganhadores_municipio' from JSON files
        detalhe_dir = input_dir / "detalhe"
        has_detail_targets = (
            "rateio" in target_datasets or "ganhadores_municipio" in target_datasets
        )
        if has_detail_targets and detalhe_dir.is_dir():
            writer_rateio = LakeWriter(
                lake_dir / SOURCE_ID / "rateio",
                DatasetDescriptor(
                    source_id=SOURCE_ID,
                    dataset_id="rateio",
                    alias="rateio",
                    partition_keys=["modalidade"],
                    partition_types=partition_types_for(["modalidade"]),
                    schema_version=SCHEMA_VERSION,
                ),
                force=force,
            )
            writer_ganhadores = LakeWriter(
                lake_dir / SOURCE_ID / "ganhadores_municipio",
                DatasetDescriptor(
                    source_id=SOURCE_ID,
                    dataset_id="ganhadores_municipio",
                    alias="ganhadores_municipio",
                    partition_keys=["modalidade"],
                    partition_types=partition_types_for(["modalidade"]),
                    schema_version=SCHEMA_VERSION,
                ),
                force=force,
            )

            # Group JSON files by modalidade
            # ``x.json.manifest.json`` é o manifesto lateral do acervo, não um JSON
            json_files = cast(
                "list[Path]",
                select_current(
                    [
                        f
                        for f in detalhe_dir.glob("*.json")
                        if not f.name.endswith(MANIFEST_SUFFIX)
                    ]
                ),
            )
            files_by_mod: dict[str, list[Path]] = {}
            for jf in json_files:
                # Format: {mod}_{concurso}@{stamp}.json
                base_part = composite_file_key(jf)
                mod = base_part.split("_")[0].lower()
                files_by_mod.setdefault(mod, []).append(jf)

            # Um concurso = um arquivo de origem = um membro do arquivo agrupado
            # ``<modalidade>.parquet`` da particao. Escrever a modalidade inteira com
            # o primeiro JSON como ``src`` (como era) fazia a reconversao apos um
            # concurso novo ser pulada por sha256 e perdia as demais linhas.
            # Uma conexao DuckDB por conversao (sessao de cada escritor), nao por
            # membro: sao dezenas de ``write_member`` pequenos por modalidade.
            with writer_rateio.session(), writer_ganhadores.session():
                for mod_slug, files in files_by_mod.items():
                    if mod_slug not in MODALIDADES:
                        logger.warning(
                            "LOTERIAS detalhe: modalidade %r desconhecida; "
                            "%d arquivo(s) ignorado(s)",
                            mod_slug,
                            len(files),
                        )
                        continue
                    partitions = {"modalidade": mod_slug}
                    targets = (
                        ("rateio", writer_rateio, RATEIO_SCHEMA, 0),
                        (
                            "ganhadores_municipio",
                            writer_ganhadores,
                            GANHADORES_SCHEMA,
                            1,
                        ),
                    )
                    for jf in sorted(files):
                        pending = [
                            t
                            for t in targets
                            if t[0] in target_datasets
                            and not self._member_current(t[1], t[0], jf, mod_slug, res)
                        ]
                        if not pending:
                            continue
                        try:
                            parsed = parse_json_detalhe(jf, mod_slug)
                        except Exception as exc:
                            res.errors.append(f"Erro em detalhe {jf.name}: {exc}")
                            continue
                        for ds_name, writer, schema, idx in pending:
                            # Sem linhas (concurso sem ganhador por municipio, por
                            # exemplo) o membro vai vazio, com o esquema: e ele que
                            # registra a origem vigente e tira do grupo as linhas
                            # da versao anterior do mesmo arquivo; sem ele o lake
                            # guardaria o membro antigo, com a origem superada.
                            rows = parsed[idx]
                            try:
                                frame = pl.DataFrame(rows, schema=schema, strict=False)
                                written = writer.write_member(
                                    frame.drop("modalidade"),
                                    jf,
                                    group_key=mod_slug,
                                    partitions=partitions,
                                    contract=contrato(ds_name),
                                    converter=f"loterias-fetcher {__version__}",
                                )
                            except Exception as exc:
                                res.errors.append(
                                    f"Erro em {ds_name} {jf.name}: {_one_line(exc)}"
                                )
                                continue
                            if written.status == "skipped":
                                res.skipped += 1
                            else:
                                res.converted += 1

        return res

    @staticmethod
    def _member_current(
        writer: LakeWriter,
        ds_name: str,
        jf: Path,
        mod_slug: str,
        res: ConvertResult,
    ) -> bool:
        """Conta ``skipped`` quando o JSON ja e membro do agrupado com o mesmo sha."""
        if writer.is_current_member(
            jf,
            group_key=mod_slug,
            partitions={"modalidade": mod_slug},
            contract=contrato(ds_name),
            contract_version=contrato(ds_name).version,
        ):
            res.skipped += 1
            return True
        return False


converter = LoteriasLakeConverter()
