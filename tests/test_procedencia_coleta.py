"""A API da Caixa não informa data: o sidecar declara a procedência "coleta"."""

from __future__ import annotations

import inspect
import io
import zipfile

import httpx2
import pytest
from quantilica.cli.sdk import FetcherApp
from quantilica.core.http import HttpClient

from loterias_fetcher.catalog import list_datasets
from loterias_fetcher.client import LoteriasClient
from loterias_fetcher.plugin import fetcher

_NOVO = hasattr(FetcherApp, "default_modified_source") and (
    "modified_source" in inspect.signature(HttpClient.download_with_manifest).parameters
)
pytestmark_novo = pytest.mark.skipif(
    not _NOVO, reason="exige quantilica-cli/core com a procedência"
)


def _xlsx() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("xl/workbook.xml", "<workbook/>")
    return buf.getvalue()


def _client(payload: bytes) -> HttpClient:
    return HttpClient(
        attempts=1,
        transport=httpx2.MockTransport(lambda r: httpx2.Response(200, content=payload)),
    )


def _meta(path):
    from quantilica.core.manifests import read_sidecar_source_meta

    return read_sidecar_source_meta(path)


def test_declara_a_procedencia_padrao() -> None:
    assert fetcher.default_modified_source == "coleta"


@pytestmark_novo
def test_sync_registra_coleta_no_sidecar(tmp_path) -> None:
    entry = next(iter(list_datasets()))
    original = fetcher.client
    fetcher.client = _client(_xlsx())
    try:
        out = fetcher.download_entry(entry, tmp_path, force=True)
    finally:
        fetcher.client = original
    meta = _meta(out)
    assert meta is not None
    assert meta.last_modified is None
    assert meta.modified_source == "coleta"


@pytestmark_novo
def test_download_xlsx_registra_coleta(tmp_path) -> None:
    client = LoteriasClient(client=_client(_xlsx()))
    out = client.download_xlsx("megasena", tmp_path / "megasena.xlsx")
    meta = _meta(out)
    assert meta is not None
    assert meta.modified_source == "coleta"


@pytestmark_novo
def test_download_contest_registra_coleta(tmp_path) -> None:
    client = LoteriasClient(client=_client(b'{"numero": 1}'))
    client.resolve_api_host = lambda: "https://api.example.test"  # type: ignore[method-assign]
    out = client.download_contest("megasena", 1, tmp_path / "1.json")
    meta = _meta(out)
    assert meta is not None
    assert meta.modified_source == "coleta"
