"""«Sta lavorando» lo dice un turno che gira, e nient'altro.

La regola, decisa dall'utente l'08/12/2026 dopo sette giri di lamentele sulla
notifica: la notifica dice che lei sta lavorando **solo** mentre un turno o un
compito sta davvero girando; se non gira niente mostra il riposo, sempre.

Quindi il lucchetto di sessione non basta (un turno morto lo lascia tenuto per
giorni), un aiutante vivo non basta, un messaggio in coda non basta, e non
c'e' nessun timer che possa dire «sta lavorando»: l'unica fonte e' il contatore
dei turni vivi (`jenny/runtime/live_turns.py`), che il loop alza all'ingresso
di un turno e abbassa nel suo ``finally``.

``running`` resta un'altra domanda, e resta prudente: il processo non si spegne
sotto un turno vero, e spegnersi quando non doveva costa un turno perso.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from jenny.runtime import lifecycle, live_turns
from jenny.runtime.lifecycle import decide, idle_report

NOW = 1_700_000_000_000


@pytest.fixture(autouse=True)
def _no_turns_left_running():
    """Ogni test parte da zero turni e non ne lascia dietro."""
    while live_turns.active() > 0:
        live_turns.end()
    yield
    while live_turns.active() > 0:
        live_turns.end()
    lifecycle._LAST_WORK = None


def _agent(*, busy: tuple[str, ...] = (), helpers: int = 0) -> SimpleNamespace:
    states = {f"t{index}": ("running", None, None) for index in range(helpers)}
    return SimpleNamespace(
        busy_session_keys=lambda: busy,
        subagents=SimpleNamespace(live_helper_states=lambda: states),
    )


def _bus(pending: int = 0) -> SimpleNamespace:
    return SimpleNamespace(inbound=SimpleNamespace(qsize=lambda: pending))


def _cron(*due_at: int | None) -> SimpleNamespace:
    jobs = [
        SimpleNamespace(id=f"job-{i}", state=SimpleNamespace(next_run_at_ms=at))
        for i, at in enumerate(due_at)
    ]
    return SimpleNamespace(list_jobs=lambda include_disabled=False: jobs)


def _report(agent, *, pending: int = 0):
    return idle_report(
        agent=agent, bus=_bus(pending), cron=_cron(), now_ms=NOW, browser_sessions=0,
    )


def test_a_session_lock_alone_does_not_mean_she_is_working() -> None:
    """Il lucchetto dice che qualcuno *ha* la sessione, non che stia lavorando."""
    report = _report(_agent(busy=("webui:1",)))
    assert report.running is True, "il processo non scende: prudenza sul sonno"
    assert report.working is False, "la notifica non deve dire che sta lavorando"
    assert decide(report, now_ms=NOW).sleep is False


def test_a_live_turn_is_what_makes_the_notification_say_working() -> None:
    live_turns.begin()
    report = _report(_agent(busy=("webui:1",)))
    assert report.running is True
    assert report.working is True


def test_a_live_turn_counts_even_without_any_lock() -> None:
    """La fonte e' il turno, non il lucchetto: se il turno gira, si dice."""
    live_turns.begin()
    report = _report(_agent())
    assert report.working is True


def test_when_the_turn_ends_the_notification_stops_saying_working() -> None:
    live_turns.begin()
    assert _report(_agent(busy=("webui:1",))).working is True
    live_turns.end()
    report = _report(_agent(busy=("webui:1",)))
    assert report.working is False, "il turno e' finito: la notifica non lo dice piu'"


def test_a_helper_that_is_alive_is_not_a_turn() -> None:
    report = _report(_agent(helpers=1))
    assert report.running is True
    assert report.working is False


def test_a_queued_message_is_not_working() -> None:
    """Un messaggio in coda e' lavoro che deve succedere, non lavoro in corso."""
    report = _report(_agent(busy=("webui:1",)), pending=1)
    assert report.running is True
    assert report.working is False


def test_the_report_carries_working_to_the_phone() -> None:
    """La notifica in Kotlin legge `working`: il nome della chiave e' il
    contratto (v. `KiraLifecycle.kt`)."""
    live_turns.begin()
    body = _report(_agent(busy=("webui:1",))).as_dict()
    assert body["working"] is True
    assert body["running"] is True


def test_the_counter_never_goes_negative() -> None:
    live_turns.end()
    live_turns.end()
    assert live_turns.active() == 0
    live_turns.begin()
    assert live_turns.active() == 1
