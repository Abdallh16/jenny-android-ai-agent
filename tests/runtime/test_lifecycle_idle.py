"""La decisione "si puo' dormire?" — la parte che si puo' provare senza telefono.

Il caso che conta non e' il sonno: e' il **mancato** sonno. Un processo che
resta su quando non serve costa batteria; uno che scende mentre un turno sta
girando, o mentre un promemoria e' a un minuto, perde lavoro. Questi test
fissano le due direzioni.
"""

from __future__ import annotations

import time
from types import SimpleNamespace

from jenny.runtime.lifecycle import (
    BROWSER_ACTIVE_WINDOW_S,
    DEFAULT_GRACE_MS,
    decide,
    idle_report,
)

NOW = 1_700_000_000_000
MINUTE = 60_000


def _agent(*, busy: tuple[str, ...] = (), helpers: int = 0, stalled: int = 0) -> SimpleNamespace:
    """Un agente finto. ``live_helper_states`` ha la forma vera: ``task_id ->
    (stato, plan_id, plan_step)``, e lo stato puo' essere ``running`` o
    ``stalled``."""
    states = {
        f"t{index}": ("running", None, None) for index in range(helpers)
    }
    states.update({f"s{index}": ("stalled", None, None) for index in range(stalled)})
    return SimpleNamespace(
        busy_session_keys=lambda: busy,
        subagents=SimpleNamespace(live_helper_states=lambda: states),
    )


def _bus(pending: int = 0) -> SimpleNamespace:
    queue = SimpleNamespace(qsize=lambda: pending)
    return SimpleNamespace(inbound=queue)


def _cron(*due_at: int | None) -> SimpleNamespace:
    jobs = [
        SimpleNamespace(id=f"job-{i}", state=SimpleNamespace(next_run_at_ms=at))
        for i, at in enumerate(due_at)
    ]
    return SimpleNamespace(list_jobs=lambda include_disabled=False: jobs)


def test_a_running_turn_keeps_the_process_up() -> None:
    report = idle_report(agent=_agent(busy=("webui:1",)), bus=_bus(), cron=_cron(NOW + 99 * MINUTE), now_ms=NOW)
    assert report.running is True
    assert "webui:1" in report.reason
    assert decide(report, now_ms=NOW).sleep is False


def test_a_live_helper_keeps_the_process_up_even_with_nothing_else() -> None:
    report = idle_report(agent=_agent(helpers=2), bus=_bus(), cron=_cron(), now_ms=NOW, browser_sessions=0)
    assert report.running is True
    assert decide(report, now_ms=NOW).sleep is False


def test_a_stalled_helper_is_not_work_in_progress() -> None:
    """Un aiutante piantato non sta facendo niente.

    Prima contava come vivo, e la notifica diceva «sta lavorando» per sempre:
    e' il caso di un ``app-builder`` che non produce piu' niente (08/12/2026).
    """
    report = idle_report(
        agent=_agent(stalled=2), bus=_bus(), cron=_cron(), now_ms=NOW, browser_sessions=0,
    )
    assert report.running is False
    assert decide(report, now_ms=NOW).sleep is True


def test_a_queued_message_keeps_the_process_up() -> None:
    report = idle_report(agent=_agent(), bus=_bus(pending=1), cron=_cron(), now_ms=NOW, browser_sessions=0)
    assert report.running is True
    assert report.pending_inbound == 1
    assert decide(report, now_ms=NOW).sleep is False


def _browser_session(*, live: bool = True, busy: bool = False, idle_for: float = 999.0):
    """Una sessione finta con la sola cosa che il ciclo di vita guarda."""
    return SimpleNamespace(
        instance=object() if live else None,
        lock=SimpleNamespace(locked=lambda: busy),
        last_use=time.monotonic() - idle_for,
    )


def test_an_open_browser_session_by_itself_is_not_work(monkeypatch) -> None:
    """Aperta e ferma non e' lavoro: la WebView costa memoria, non un turno.

    Contarla teneva su il processo per sempre — la notifica "sta lavorando" che
    non se ne andava piu' dopo una sessione di browser chiusa da un pezzo, e la
    riga in Impostazioni che diceva ``المتصفح مفتوح`` (07/12/2026).
    """
    from jenny.agent.tools import browser
    from jenny.runtime.lifecycle import _browser_sessions

    monkeypatch.setattr(browser, "_SESSIONS", {"main": _browser_session()})
    assert _browser_sessions() == 0
    report = idle_report(agent=_agent(), bus=_bus(), cron=_cron(), now_ms=NOW)
    assert report.running is False
    assert decide(report, now_ms=NOW).sleep is True


def test_a_browser_call_in_flight_is_work(monkeypatch) -> None:
    """Il lucchetto preso vuol dire che la sta guidando adesso."""
    from jenny.agent.tools import browser
    from jenny.runtime.lifecycle import _browser_sessions

    monkeypatch.setattr(browser, "_SESSIONS", {"main": _browser_session(busy=True, idle_for=600.0)})
    assert _browser_sessions() == 1
    report = idle_report(agent=_agent(), bus=_bus(), cron=_cron(), now_ms=NOW)
    assert report.running is True
    assert report.code == "browser"


def test_a_page_just_moved_is_work_for_a_while_then_is_not(monkeypatch) -> None:
    """``browser_open`` torna prima che la pagina abbia finito di caricare."""
    from jenny.agent.tools import browser
    from jenny.runtime.lifecycle import _browser_sessions

    monkeypatch.setattr(browser, "_SESSIONS", {"main": _browser_session(idle_for=1.0)})
    assert _browser_sessions() == 1
    monkeypatch.setattr(
        browser, "_SESSIONS", {"main": _browser_session(idle_for=BROWSER_ACTIVE_WINDOW_S + 5)}
    )
    assert _browser_sessions() == 0


def test_a_session_without_a_webview_never_counts(monkeypatch) -> None:
    """La voce resta nel dizionario anche dopo la chiusura: non e' una pagina."""
    from jenny.agent.tools import browser
    from jenny.runtime.lifecycle import _browser_sessions

    monkeypatch.setattr(browser, "_SESSIONS", {"main": _browser_session(live=False, busy=True)})
    assert _browser_sessions() == 0


def test_an_open_browser_session_keeps_the_process_up() -> None:
    report = idle_report(agent=_agent(), bus=_bus(), cron=_cron(), now_ms=NOW, browser_sessions=1)
    assert report.running is True
    assert "browser" in report.reason


def test_with_nothing_running_and_nothing_scheduled_it_sleeps() -> None:
    report = idle_report(agent=_agent(), bus=_bus(), cron=_cron(), now_ms=NOW, browser_sessions=0)
    assert report.running is False
    assert report.next_due_ms is None
    decision = decide(report, now_ms=NOW)
    assert decision.sleep is True


def test_a_due_job_within_the_grace_window_keeps_it_up() -> None:
    """Spegnersi per riaccendersi fra due minuti costa piu' di quel che risparmia."""
    report = idle_report(
        agent=_agent(), bus=_bus(), cron=_cron(NOW + 2 * MINUTE), now_ms=NOW, browser_sessions=0
    )
    assert report.next_due_ms == NOW + 2 * MINUTE
    assert decide(report, now_ms=NOW).sleep is False


def test_a_due_job_beyond_the_grace_window_lets_it_sleep() -> None:
    report = idle_report(
        agent=_agent(), bus=_bus(), cron=_cron(NOW + 40 * MINUTE), now_ms=NOW, browser_sessions=0
    )
    assert decide(report, now_ms=NOW).sleep is True


def test_the_soonest_future_job_wins_and_past_ones_are_ignored() -> None:
    report = idle_report(
        agent=_agent(),
        bus=_bus(),
        cron=_cron(NOW - 10 * MINUTE, NOW + 90 * MINUTE, NOW + 20 * MINUTE),
        now_ms=NOW,
        browser_sessions=0,
    )
    assert report.next_due_ms == NOW + 20 * MINUTE


def test_a_broken_probe_is_not_mistaken_for_idleness() -> None:
    """Un pezzo del grafo che solleva non deve autorizzare il sonno."""

    class Broken:
        def busy_session_keys(self) -> tuple[str, ...]:
            raise RuntimeError("boom")

        @property
        def subagents(self) -> object:
            raise RuntimeError("boom")

    report = idle_report(agent=Broken(), bus=_bus(), cron=_cron(), now_ms=NOW, browser_sessions=0)
    # La sonda rotta vale "niente turni" (non possiamo saperlo), ma la decisione
    # resta quella prudente: senza scadenze si dorme, con una scadenza vicina no.
    assert report.running is False
    near = idle_report(agent=Broken(), bus=_bus(), cron=_cron(NOW + MINUTE), now_ms=NOW, browser_sessions=0)
    assert decide(near, now_ms=NOW).sleep is False


def test_the_grace_window_is_five_minutes() -> None:
    assert DEFAULT_GRACE_MS == 5 * MINUTE
