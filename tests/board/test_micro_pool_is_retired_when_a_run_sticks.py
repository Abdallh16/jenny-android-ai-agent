"""Due lettori piantati non devono fermare il tabellone per sempre.

Il difetto (audit delle mini-app, 08/12/2026): il pool dei lettori ha due
worker, e un thread fermo dentro una chiamata C non si uccide. Dopo due lettori
piantati ogni giro nuovo resta in coda dietro i due morti: il tabellone smette
di aggiornarsi e niente lo dice, perche' non c'e' nessun errore — c'e' solo
silenzio. Qui si prova che quando un giro viene dichiarato piantato il pool si
abbandona, e che il giro dopo ne ha uno nuovo.
"""

from __future__ import annotations

import inspect

import pytest

from jenny.apps import reader
from jenny.board import micro as mc


class _FakePool:
    """Un pool che si lascia guardare: registra come e' stato chiuso."""

    def __init__(self) -> None:
        self.shutdowns: list[bool] = []

    def shutdown(self, wait: bool = True, cancel_futures: bool = False) -> None:
        self.shutdowns.append(wait)


@pytest.fixture(autouse=True)
def _clean_pool(monkeypatch):
    monkeypatch.setattr(mc, "_pool", None, raising=False)
    yield
    monkeypatch.setattr(mc, "_pool", None, raising=False)


def test_retiring_does_not_wait_for_the_thread_that_never_stops(monkeypatch) -> None:
    pool = _FakePool()
    monkeypatch.setattr(mc, "_pool", pool, raising=False)

    mc.retire_executor("test")

    assert pool.shutdowns == [False], "aspettare un thread piantato e' aspettare per sempre"
    assert mc._pool is None


def test_the_next_run_gets_a_new_pool(monkeypatch) -> None:
    pool = _FakePool()
    monkeypatch.setattr(mc, "_pool", pool, raising=False)

    mc.retire_executor("test")
    fresh = mc._executor()

    assert fresh is not pool
    assert mc._executor() is fresh, "il pool nuovo e' uno solo, come prima"
    fresh.shutdown(wait=False)


def test_retiring_without_a_pool_is_not_an_error() -> None:
    mc.retire_executor("niente da abbandonare")
    assert mc._pool is None


def test_a_stuck_run_is_marked_and_the_pool_goes_with_it(monkeypatch) -> None:
    """Le due cose insieme: segnare senza abbandonare lascia il worker occupato."""
    pool = _FakePool()
    monkeypatch.setattr(mc, "_pool", pool, raising=False)
    monkeypatch.setattr(mc, "_stuck", set(), raising=False)

    mc.mark_stuck("apps/apps/portafoglio")

    assert "apps/apps/portafoglio" in mc._stuck
    assert pool.shutdowns == [False]
    assert mc._pool is None


def test_the_reader_declares_a_run_stuck_through_that_one_call() -> None:
    """Il ramo «non si e' fermato» passa da ``mark_stuck``, non da ``_stuck.add``.

    Senza questo, la prossima modifica al ramo puo' segnare il lettore e
    lasciare il pool occupato — esattamente il difetto di partenza.
    """
    source = inspect.getsource(reader)
    assert "mc.mark_stuck(" in source
    assert "_stuck.add(" not in source
