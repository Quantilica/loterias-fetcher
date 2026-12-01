"""A conversão do detalhe usa uma conexão DuckDB por dataset, não uma por membro."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pytest

from loterias_fetcher.lake import converter

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def test_detalhe_abre_uma_conexao_por_dataset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    detalhe = tmp_path / "raw" / "detalhe"
    detalhe.mkdir(parents=True)
    data = json.loads((FIXTURES_DIR / "megasena_3000.json").read_text())
    for mod in ("megasena", "quina", "lotofacil", "lotomania"):
        (detalhe / f"{mod}@20261109.json").write_text(
            json.dumps(data), encoding="utf-8"
        )
    lake = tmp_path / "lake"
    lake.mkdir()

    conexoes: list[int] = []
    real = duckdb.connect

    def espiao(*args, **kwargs):
        conexoes.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(duckdb, "connect", espiao)

    res = converter.convert(
        tmp_path / "raw", lake, datasets=["rateio", "ganhadores_municipio"]
    )

    assert res.errors == []
    assert res.converted == 8  # 4 modalidades x 2 datasets
    # Sem sessão seriam 8 (uma por membro); com ela, uma por dataset.
    assert len(conexoes) == 2
