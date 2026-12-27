"""Ligação do detector de regeração ao download do plugin (``download_entry``)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from quantilica.cli.sdk import FetcherApp
from test_regeneracao import _sidecar, _xlsx

from loterias_fetcher import plugin

_ENTRADA = {
    "id": "quina",
    "base_id": "quina",
    "group": "concursos",
    "ext": "xlsx",
    "url": "https://example.invalid/download?modalidade=Quina",
}


@pytest.fixture
def servidor(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Troca o download do SDK por um que grava o XLSX de ``estado["arquivo"]``."""
    estado: dict[str, Any] = {"dia": "20261225", "kwargs": {}}

    def baixar(self: Any, entry: dict[str, Any], output_dir: Path, **kw: Any) -> Path:
        alvo = output_dir / "concursos" / f"quina@{estado['dia']}.xlsx"
        alvo.parent.mkdir(parents=True, exist_ok=True)
        if estado.get("repetir_bytes") is not None:
            existente = estado["repetir_bytes"]
            return existente  # o core devolve a versão que já tinha os mesmos bytes
        _xlsx(alvo, **estado["xlsx"])
        _sidecar(alvo, fetched_at="2026-12-25T05:00:00Z")
        return alvo

    monkeypatch.setattr(FetcherApp, "download_entry", baixar)
    return estado


def test_download_entry_descarta_a_regeracao_e_nao_conta_como_baixado(
    tmp_path: Path, servidor: dict[str, Any]
) -> None:
    pasta = tmp_path / "concursos"
    pasta.mkdir()
    vigente = _xlsx(pasta / "quina@20261224.xlsx", carimbo="2026-12-24T04:00:00Z")
    _sidecar(vigente)
    servidor["xlsx"] = {"carimbo": "2026-12-25T04:01:25+00:00"}

    salvo = plugin.fetcher.download_entry(_ENTRADA, tmp_path)

    assert salvo == vigente
    assert not (pasta / "quina@20261225.xlsx").exists()
    assert plugin.fetcher.download_skip_reason(_ENTRADA, salvo) == (
        plugin.RAZAO_REGERADO
    )
    assert plugin.fetcher.download_skip_reason(_ENTRADA, salvo) is None


def test_download_entry_grava_versao_nova_com_sorteio_novo(
    tmp_path: Path, servidor: dict[str, Any]
) -> None:
    pasta = tmp_path / "concursos"
    pasta.mkdir()
    vigente = _xlsx(pasta / "quina@20261224.xlsx", carimbo="2026-12-24T04:00:00Z")
    _sidecar(vigente)
    servidor["xlsx"] = {"sheet": "<sheet>concurso novo</sheet>"}

    salvo = plugin.fetcher.download_entry(_ENTRADA, tmp_path)

    assert salvo == pasta / "quina@20261225.xlsx" and salvo.exists()
    assert plugin.fetcher.download_skip_reason(_ENTRADA, salvo) is None


def test_download_entry_nao_mexe_na_versao_que_o_core_devolveu_por_bytes_iguais(
    tmp_path: Path, servidor: dict[str, Any]
) -> None:
    """Histórico antigo com versões diárias iguais: só o que foi gravado agora conta."""
    pasta = tmp_path / "concursos"
    pasta.mkdir()
    for dia in ("20261223", "20261224"):
        _sidecar(
            _xlsx(pasta / f"quina@{dia}.xlsx", carimbo=f"2026-12-{dia[-2:]}T04:00:00Z")
        )
    servidor["repetir_bytes"] = pasta / "quina@20261224.xlsx"

    salvo = plugin.fetcher.download_entry(_ENTRADA, tmp_path)

    assert salvo == pasta / "quina@20261224.xlsx"
    assert sorted(p.name for p in pasta.glob("*.xlsx")) == [
        "quina@20261223.xlsx",
        "quina@20261224.xlsx",
    ]
    assert plugin.fetcher.download_skip_reason(_ENTRADA, salvo) is None


def test_download_entry_primeira_coleta(
    tmp_path: Path, servidor: dict[str, Any]
) -> None:
    servidor["xlsx"] = {}
    salvo = plugin.fetcher.download_entry(_ENTRADA, tmp_path)
    assert salvo.exists()
    assert plugin.fetcher.download_skip_reason(_ENTRADA, salvo) is None
