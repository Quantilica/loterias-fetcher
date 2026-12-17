"""Tests for the typed Parquet of the Loterias lake (column contracts)."""

from __future__ import annotations

import json
import shutil
from datetime import date
from decimal import Decimal
from importlib import resources
from pathlib import Path

import pytest

pytest.importorskip("quantilica.analytics.lake")

import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402
from quantilica.analytics.lake import check_dataset  # noqa: E402
from quantilica.analytics.lake_nomes import (  # noqa: E402
    nome_conforma,
    tipo_logico_de_arrow,
    tipos_logicos_esperados,
)
from quantilica.analytics.schema import DataContract  # noqa: E402
from test_lake_entrada_inesperada import _json, _mk, _xlsx  # noqa: E402

from loterias_fetcher.constants import MODALIDADES  # noqa: E402
from loterias_fetcher.lake import DATASETS, SOURCE_ID, contrato, converter  # noqa: E402

FIXTURES_DIR = Path(__file__).parent / "fixtures"
DATE = "date32[day]"
DEC2 = "decimal128(18, 2)"

SCHEMAS = {
    "concursos": {
        "concurso": "int32",
        "data_sorteio": DATE,
        "dezenas": "string",
        "valor_arrecadacao_total": DEC2,
        "acumulou": "bool",
        "valor_acumulado": DEC2,
        "valor_estimativa_premio": DEC2,
    },
    "rateio": {
        "concurso": "int32",
        "faixa": "int32",
        "descricao_faixa": "string",
        "quantidade_ganhadores": "int32",
        "valor_premio": DEC2,
        "_origem": "string",
    },
    "ganhadores_municipio": {
        "concurso": "int32",
        "posicao": "int32",
        "nome_municipio": "string",
        "sigla_uf": "string",
        "quantidade_ganhadores": "int32",
        "_origem": "string",
    },
}

HEADER = [
    "Concurso",
    "Data Sorteio",
    "Bola1",
    "Bola2",
    "Arrecadação Total",
    "Acumulado 7 acertos",
    "Estimativa Prêmio",
]
ROWS = [
    ["1", "19/05/2018", "3", "25", "R$6.992.952,00", "Não", "R$500.000,00"],
    ["2", "22/05/2018", "8", "11", "R$5.190.026,50", "Sim", "R$1.234.567,89"],
    ["3", "26/05/2018", "9", "7", "-", "sim", ""],
]


def _parquets(lake: Path, dataset_id: str) -> list[Path]:
    return sorted((lake / SOURCE_ID / dataset_id).rglob("*.parquet"))


def _convert_concursos(tmp_path: Path, header=HEADER, rows=ROWS, name="megasena"):
    raw, lake = tmp_path / "raw", tmp_path / "lake"
    _xlsx(raw / "concursos" / f"{name}@20261101.xlsx", header, rows)
    return converter.convert(raw, lake, datasets=["concursos"]), lake


def _detalhe(tmp_path: Path, payload: dict):
    raw, lake = tmp_path / "raw", tmp_path / "lake"
    _json(_mk(raw / "detalhe"), payload)
    result = converter.convert(raw, lake, datasets=["rateio", "ganhadores_municipio"])
    return result, lake


# --- contracts packaged with the fetcher ----------------------------------------------


@pytest.mark.parametrize("dataset_id", DATASETS)
def test_contract_is_packaged_and_found_by_importlib_resources(
    dataset_id: str,
) -> None:
    resource = (
        resources.files("loterias_fetcher") / "contratos" / f"{dataset_id}.columns.toml"
    )
    assert resource.is_file()

    contract = contrato(dataset_id)

    assert isinstance(contract, DataContract)
    assert contract.dataset_id == dataset_id
    assert contract.version == 2
    assert contract.conformado
    assert contract.colunas_extras == "erro"
    assert contrato(dataset_id) is contract  # cached


def test_every_packaged_contract_belongs_to_a_dataset() -> None:
    folder = resources.files("loterias_fetcher") / "contratos"
    names = {
        item.name.removesuffix(".columns.toml")
        for item in folder.iterdir()
        if item.name.endswith(".columns.toml")
    }
    assert names == set(DATASETS)


def test_missing_contract_is_an_error() -> None:
    with pytest.raises(FileNotFoundError, match="nao-existe"):
        contrato("nao-existe")


ORDINAIS = {"concurso", "faixa", "posicao"}


@pytest.mark.parametrize("dataset_id", DATASETS)
def test_contract_definition_names_and_descriptions(dataset_id: str) -> None:
    contract = contrato(dataset_id)

    contract.check_definition()
    for f in contract.fields:
        assert f.description, f"{dataset_id}.{f.name} sem descricao"
        assert f.nome_na_fonte, f"{dataset_id}.{f.name} sem nome_na_fonte"
        assert nome_conforma(f.name), f"{dataset_id}.{f.name} fora do padrão"
        assert f.description.rstrip().endswith("."), f"{dataset_id}.{f.name}"
        if f.tipo and f.tipo.startswith(("decimal", "float", "int")):
            assert f.unidade or f.name in ORDINAIS, f"{dataset_id}.{f.name}"


@pytest.mark.parametrize("dataset_id", DATASETS)
def test_contract_survives_a_toml_round_trip(dataset_id: str) -> None:
    contract = contrato(dataset_id)

    again = DataContract.from_toml(contract.to_toml())

    assert again.sha256() == contract.sha256()
    assert [f.name for f in again.fields] == [f.name for f in contract.fields]


# --- concursos ------------------------------------------------------------------------


def _check_types(parquet: Path, expected: dict[str, str]) -> None:
    schema = pq.read_schema(parquet)
    assert {f.name: str(f.type) for f in schema} == expected
    for f in schema:
        assert not pa.types.is_large_string(f.type), f.name
        assert not pa.types.is_null(f.type), f.name
        assert not pa.types.is_dictionary(f.type), f.name
        expected_logic = tipos_logicos_esperados(f.name)
        if expected_logic is not None:
            assert tipo_logico_de_arrow(str(f.type)) in expected_logic, f.name


def test_concursos_names_types_and_values(tmp_path: Path) -> None:
    result, lake = _convert_concursos(tmp_path)

    assert (result.converted, result.errors) == (1, [])
    [parquet] = _parquets(lake, "concursos")
    _check_types(parquet, SCHEMAS["concursos"])
    assert pq.read_schema(parquet).names == [
        f.name for f in contrato("concursos").fields
    ]
    rows = pq.ParquetFile(parquet).read().to_pylist()
    assert rows[0] == {
        "concurso": 1,
        "data_sorteio": date(2018, 5, 19),
        "dezenas": "03, 25",
        "valor_arrecadacao_total": Decimal("6992952.00"),
        "acumulou": False,
        "valor_acumulado": None,
        "valor_estimativa_premio": Decimal("500000.00"),
    }
    assert rows[1]["valor_arrecadacao_total"] == Decimal("5190026.50")
    assert rows[1]["valor_estimativa_premio"] == Decimal("1234567.89")
    assert rows[1]["acumulou"] is True
    assert rows[2]["valor_arrecadacao_total"] is None  # "-" vira nulo
    assert rows[2]["valor_estimativa_premio"] is None  # vazio
    assert rows[2]["acumulou"] is True  # "sim" em minúsculas
    assert check_dataset(lake / SOURCE_ID / "concursos") == []


def test_partition_key_stays_in_the_path_not_in_the_parquet(tmp_path: Path) -> None:
    _, lake = _convert_concursos(tmp_path)

    [parquet] = _parquets(lake, "concursos")
    assert parquet.parent.name == "modalidade=megasena"
    assert "modalidade" not in pq.read_schema(parquet).names


def test_empty_dezenas_of_federal_are_null(tmp_path: Path) -> None:
    header = ["Extração", "Data Sorteio", "1º prêmio", "Valor 1º prêmio"]
    result, lake = _convert_concursos(
        tmp_path, header, [["6100", "04/11/2026", "012345", "R$500.000,00"]], "federal"
    )

    assert result.errors == []
    [parquet] = _parquets(lake, "concursos")
    _check_types(parquet, SCHEMAS["concursos"])
    row = pq.ParquetFile(parquet).read().to_pylist()[0]
    assert row["dezenas"] is None
    assert row["valor_arrecadacao_total"] is None
    assert row["concurso"] == 6100


def test_footer_records_schema_contract_and_converter(tmp_path: Path) -> None:
    _, lake = _convert_concursos(tmp_path)

    [parquet] = _parquets(lake, "concursos")
    meta = {k.decode(): v.decode() for k, v in pq.read_schema(parquet).metadata.items()}
    assert meta["quantilica.schema_version"] == "2"
    assert meta["quantilica.contract.version"] == "2"
    assert meta["quantilica.contract.id"] == "concursos"
    assert meta["quantilica.contract.sha256"] == contrato("concursos").sha256()
    assert "loterias-fetcher" in meta["quantilica.converter"]
    assert "quantilica.cast_nulls" not in meta or not json.loads(
        meta["quantilica.cast_nulls"]
    )
    descriptor = json.loads(
        (lake / SOURCE_ID / "concursos" / "_dataset.json").read_text()
    )
    assert descriptor["schema_version"] == 2
    assert descriptor["contract_version"] == 2


def test_all_eleven_real_spreadsheets_share_one_schema(tmp_path: Path) -> None:
    raw, lake = tmp_path / "raw", tmp_path / "lake"
    (raw / "concursos").mkdir(parents=True)
    for slug in MODALIDADES:
        shutil.copy2(
            FIXTURES_DIR / f"{slug}.xlsx", raw / "concursos" / f"{slug}@20261101.xlsx"
        )

    result = converter.convert(raw, lake, datasets=["concursos"])

    assert (result.converted, result.errors) == (11, [])
    parquets = _parquets(lake, "concursos")
    assert len(parquets) == 11
    for parquet in parquets:
        _check_types(parquet, SCHEMAS["concursos"])
    assert check_dataset(lake / SOURCE_ID / "concursos") == []
    by_mod = {
        p.parent.name.removeprefix("modalidade="): pq.ParquetFile(p).read()
        for p in parquets
    }
    assert by_mod["megasena"].column("dezenas").null_count == 0


def test_invalid_date_fails_the_file_with_the_column(tmp_path: Path) -> None:
    rows = [[*ROWS[0][:1], "31/02/2018", *ROWS[0][2:]]]

    result, lake = _convert_concursos(tmp_path, rows=rows)

    assert result.converted == 0
    [error] = result.errors
    assert "megasena@20261101.xlsx" in error
    assert "data_sorteio" in error
    assert not _parquets(lake, "concursos")


def test_missing_date_is_null_not_a_failure(tmp_path: Path) -> None:
    rows = [[*ROWS[0][:1], "", *ROWS[0][2:]]]

    result, lake = _convert_concursos(tmp_path, rows=rows)

    assert result.errors == []
    [parquet] = _parquets(lake, "concursos")
    assert pq.ParquetFile(parquet).read().column("data_sorteio").to_pylist() == [None]


def test_second_run_skips_and_edited_contract_version_reconverts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw, lake = tmp_path / "raw", tmp_path / "lake"
    _xlsx(raw / "concursos" / "megasena@20261101.xlsx", HEADER, ROWS)
    payload = {
        "numero": 3000,
        "listaRateioPremio": [{"faixa": 1, "descricaoFaixa": "6 acertos"}],
        "listaMunicipioUFGanhadores": [{"posicao": 1, "municipio": "X", "uf": "SP"}],
    }
    _json(_mk(raw / "detalhe"), payload)
    assert converter.convert(raw, lake).converted == 3

    again = converter.convert(raw, lake)
    assert (again.converted, again.skipped, again.errors) == (0, 3, [])

    for dataset_id in DATASETS:
        edited = DataContract.from_toml(
            contrato(dataset_id)
            .to_toml()
            .replace("contract_version = 2", "contract_version = 3")
        )
        monkeypatch.setattr(
            "loterias_fetcher.lake.contrato",
            lambda _id, _e=edited, _d=dataset_id: _e if _id == _d else contrato(_id),
        )
        redone = converter.convert(raw, lake, datasets=[dataset_id])
        assert (redone.converted, redone.skipped, redone.errors) == (1, 0, []), (
            dataset_id
        )


# --- rateio e ganhadores_municipio ----------------------------------------------------

DETALHE = {
    "numero": 3000,
    "listaRateioPremio": [
        {
            "faixa": 1,
            "descricaoFaixa": "6 acertos",
            "numeroDeGanhadores": 0,
            "valorPremio": 0.0,
        },
        {
            "faixa": 2,
            "descricaoFaixa": "5 acertos",
            "numeroDeGanhadores": 85,
            "valorPremio": 42123.45,
        },
    ],
    "listaMunicipioUFGanhadores": [
        {"posicao": 1, "ganhadores": 1, "municipio": "Sao Paulo", "uf": "sp"},
        {"posicao": 2, "ganhadores": 2, "municipio": "CANAL ELETRONICO", "uf": "--"},
    ],
}


def test_detalhe_names_types_and_values(tmp_path: Path) -> None:
    result, lake = _detalhe(tmp_path, DETALHE)

    assert (result.converted, result.errors) == (2, [])
    for dataset_id in ("rateio", "ganhadores_municipio"):
        [parquet] = _parquets(lake, dataset_id)
        _check_types(parquet, SCHEMAS[dataset_id])
        assert check_dataset(lake / SOURCE_ID / dataset_id) == []
    rateio = pq.ParquetFile(_parquets(lake, "rateio")[0]).read().to_pylist()
    assert rateio[1] == {
        "concurso": 3000,
        "faixa": 2,
        "descricao_faixa": "5 acertos",
        "quantidade_ganhadores": 85,
        "valor_premio": Decimal("42123.45"),
        "_origem": "megasena_3000",
    }
    assert rateio[0]["valor_premio"] == Decimal("0.00")
    ganhadores = (
        pq.ParquetFile(_parquets(lake, "ganhadores_municipio")[0]).read().to_pylist()
    )
    assert [(g["nome_municipio"], g["sigla_uf"]) for g in ganhadores] == [
        ("Sao Paulo", "SP"),
        ("CANAL ELETRONICO", "--"),
    ]
    assert [g["quantidade_ganhadores"] for g in ganhadores] == [1, 2]


def test_detalhe_prize_with_more_than_two_decimals_fails_the_member(
    tmp_path: Path,
) -> None:
    payload = {
        "numero": 3000,
        "listaRateioPremio": [{"faixa": 1, "valorPremio": 1.234}],
    }

    result, lake = _detalhe(tmp_path, payload)

    assert any("valor_premio" in e for e in result.errors)
    assert not _parquets(lake, "rateio")


def test_detalhe_without_winners_keeps_the_typed_empty_member(tmp_path: Path) -> None:
    payload = {
        "numero": 3000,
        "listaRateioPremio": [],
        "listaMunicipioUFGanhadores": [],
    }

    result, lake = _detalhe(tmp_path, payload)

    assert (result.converted, result.errors) == (2, [])
    for dataset_id in ("rateio", "ganhadores_municipio"):
        [parquet] = _parquets(lake, dataset_id)
        assert pq.ParquetFile(parquet).read().num_rows == 0
        _check_types(parquet, SCHEMAS[dataset_id])
