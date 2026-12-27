"""Ligação do detector de regeração ao download do plugin (``download_entry``)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx2
import pytest
from quantilica.cli.sdk import FetcherApp
from quantilica.core.http import HttpClient
from quantilica.core.manifests import read_sidecar_verified_at
from test_regeneracao import _sidecar, _xlsx
from typer.testing import CliRunner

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


def test_download_entry_json_nao_olha_a_pasta_nem_o_detector(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Entrada que não é XLSX (o detalhe em JSON) segue direto para o download."""
    alvo = tmp_path / "detalhe" / "quina_1@20261225.json"

    def baixar(self: Any, entry: dict[str, Any], output_dir: Path, **kw: Any) -> Path:
        return alvo

    def proibido(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a pasta não devia ser listada")

    monkeypatch.setattr(FetcherApp, "download_entry", baixar)
    monkeypatch.setattr(plugin.LoteriasFetcherApp, "_impressao", proibido)
    monkeypatch.setattr(plugin, "reconciliar", proibido)
    entrada = {**_ENTRADA, "id": "quina_1", "group": "detalhe", "ext": "json"}
    assert plugin.fetcher.download_entry(entrada, tmp_path) == alvo
    assert plugin.fetcher.download_entry(entrada, tmp_path, dry_run=True) == alvo


def test_sync_conta_a_regeracao_como_pulada_e_sai_com_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ponta a ponta (API falsa): quina regerada, as outras modalidades novas."""
    xlsx = _xlsx(tmp_path / "servido.xlsx", carimbo="2026-12-26T04:00:00+00:00")
    corpo = xlsx.read_bytes()
    saida = tmp_path / "out"
    (saida / "concursos").mkdir(parents=True)
    vigente = _xlsx(
        saida / "concursos" / "quina@20200101.xlsx", carimbo="2020-01-01T04:00:00Z"
    )
    _sidecar(vigente)

    def api(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200, content=corpo, headers={"Content-Type": "application/xlsx"}
        )

    http = HttpClient(transport=httpx2.MockTransport(api))
    http.attempts = 1
    monkeypatch.setattr(plugin.fetcher, "client", http)
    resumo = tmp_path / "resumo.json"

    resultado = CliRunner().invoke(
        plugin.app,
        ["sync", "concursos", "-o", str(saida), "--summary-json", str(resumo)],
    )

    assert resultado.exit_code == 0, resultado.output
    dados = json.loads(resumo.read_text(encoding="utf-8"))
    assert dados["status"] == "success" and dados["failed"] == 0
    assert dados["skipped_items"] == [{"id": "quina", "reason": "regerado-sem-mudanca"}]
    assert dados["total"] == 11 and dados["downloaded"] == 10
    assert dados["skipped"] == 1
    assert sorted(p.name for p in (saida / "concursos").glob("quina@*.xlsx")) == [
        "quina@20200101.xlsx"
    ]
    assert read_sidecar_verified_at(vigente) is not None
    assert len(list((saida / "concursos").glob("*.xlsx"))) == 11
