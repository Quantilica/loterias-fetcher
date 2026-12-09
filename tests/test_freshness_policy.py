"""Política de frescor declarada e o carimbo do nome do bruto.

A API da Caixa não manda ``Last-Modified`` nem ``ETag``: a política é
``REMOTE_ONLY`` (deduplicação por conteúdo, sha256) e o nome do bruto usa a data
da coleta. Estes testes (offline) travam a política e o fallback de nome.
"""

from __future__ import annotations

import datetime as dt
import types
from pathlib import Path

import pytest
from quantilica.core.sync import FreshnessPolicy

from loterias_fetcher import storage as storage_module
from loterias_fetcher.plugin import fetcher
from loterias_fetcher.storage import DataRepository

_CONCURSO = {
    "id": "loterias",
    "base_id": "loterias",
    "group": "concursos",
    "ext": "xlsx",
    "concurso": 1234,
}


class _AnyDate(type):
    """Metaclasse que mantém ``isinstance(x, dt.date)`` verdadeiro para datas reais."""

    def __instancecheck__(cls, obj: object) -> bool:
        return isinstance(obj, dt.date)


def _frozen_dt(today: dt.date) -> types.SimpleNamespace:
    """Substitui o módulo ``datetime`` do storage com ``date.today()`` fixo."""

    class _FrozenDate(dt.date, metaclass=_AnyDate):
        @classmethod
        def today(cls) -> dt.date:
            return today

    return types.SimpleNamespace(
        date=_FrozenDate,
        datetime=dt.datetime,
        time=dt.time,
        timedelta=dt.timedelta,
        timezone=dt.timezone,
    )


def test_freshness_policy_declared() -> None:
    assert fetcher.freshness_policy == FreshnessPolicy.REMOTE_ONLY
    assert fetcher.freshness_policy != FreshnessPolicy.HEAD_OR_MANIFEST


def test_nome_usa_a_data_da_coleta_sem_last_modified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sem data confiável do servidor, o nome cai no dia do download."""
    monkeypatch.setattr(storage_module, "dt", _frozen_dt(dt.date(2026, 11, 3)))
    path = DataRepository(tmp_path).path_for_entry(_CONCURSO)

    assert path.name == "loterias_c1234@20261103.xlsx"
    assert path.parent.name == "concursos"


def test_nome_usa_o_last_modified_quando_fornecido(tmp_path: Path) -> None:
    path = DataRepository(tmp_path).path_for_entry(
        _CONCURSO, last_modified=dt.date(2026, 10, 28)
    )

    assert path.name == "loterias_c1234@20261028.xlsx"
