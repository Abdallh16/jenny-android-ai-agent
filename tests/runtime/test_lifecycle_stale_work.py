"""Il lucchetto dice che qualcuno **ha** la sessione, non che stia lavorando.

Un turno morto a meta' lascia il lucchetto di sessione tenuto per sempre, e
niente lo ruota finche' non arriva un turno nuovo su quella chiave: su un
telefono che si riapre ogni giorno quel turno non arriva mai, e la notifica
diceva «sta lavorando» a vuoto per giorni (08/12/2026).

Qui si fissa la regola che la rende onesta: senza **nessun** segno di lavoro
per ``STALE_WORK_S`` la notifica tace (``working`` falso) mentre il processo
resta su (``running`` vero). Le due domande sono separate apposta — spegnersi
sotto un turno vero costa un turno, e sbagliare da quel lato non si perdona.
"""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from jenny.runtime import lifecycle
from jenny.runtime.lifecycle import (
    STALE_WORK_S,
    decide,
    idle_report,
    note_work,
)

NOW = 1_700_000_000_000
MINUTE = 60_000


@pytest.fixture(autouse=True)
def _forget_the_clock():
    """Ogni test parte senza segni di lavoro e li lascia a zero.

    Senza, l'orologio e' di processo e un test che lo sposta deciderebbe per
    quelli dopo.
    """
    lifecycle._LAST_WORK = None
    yield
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


def _silent_for(seconds: float) -> None:
    note_work(time.monotonic() - seconds)


def test_a_lock_with_no_sign_of_life_stops_the_notification_not_the_process() -> None:
    _silent_for(STALE_WORK_S + 60)
    report = idle_report(
        agent=_agent(busy=("webui:1",)), bus=_bus(), cron=_cron(), now_ms=NOW,
        browser_sessions=0,
    )
    assert report.running is True, "il processo non scende: prudenza sul sonno"
    assert report.working is False, "la notifica non deve dire che sta lavorando"
    assert report.code == "busy_turn_stale"
    assert decide(report, now_ms=NOW).sleep is False


def test_recent_work_keeps_the_notification_on() -> None:
    note_work()
    report = idle_report(
        agent=_agent(busy=("webui:1",)), bus=_bus(), cron=_cron(), now_ms=NOW,
        browser_sessions=0,
    )
    assert report.running is True
    assert report.working is True
    assert report.code == "busy_turn"


def test_a_helper_that_never_reports_is_not_working() -> None:
    _silent_for(STALE_WORK_S + 1)
    report = idle_report(
        agent=_agent(helpers=1), bus=_bus(), cron=_cron(), now_ms=NOW, browser_sessions=0,
    )
    assert report.running is True
    assert report.working is False
    assert report.code == "helpers_stale"


def test_a_queued_message_is_work_even_when_the_turn_is_silent() -> None:
    """Un messaggio in coda e' lavoro che *deve* succedere: la notifica resta."""
    _silent_for(STALE_WORK_S + 60)
    report = idle_report(
        agent=_agent(busy=("webui:1",)), bus=_bus(pending=1), cron=_cron(), now_ms=NOW,
        browser_sessions=0,
    )
    assert report.running is True
    assert report.working is True
    assert report.code == "busy_turn"


def test_without_any_sign_of_work_the_lock_is_believed() -> None:
    """Nessun segno ancora (appena avviata): si crede al lucchetto, come prima."""
    report = idle_report(
        agent=_agent(busy=("webui:1",)), bus=_bus(), cron=_cron(), now_ms=NOW,
        browser_sessions=0,
    )
    assert report.working is True
    assert report.code == "busy_turn"


def test_the_report_carries_working_to_the_phone() -> None:
    """La notifica in Kotlin legge `working`, e senza il campo ricade su
    `running`: il nome della chiave e' il contratto (v. `KiraLifecycle.kt`)."""
    note_work()
    report = idle_report(
        agent=_agent(busy=("webui:1",)), bus=_bus(), cron=_cron(), now_ms=NOW,
        browser_sessions=0,
    )
    body = report.as_dict()
    assert body["working"] is True
    assert body["running"] is True
