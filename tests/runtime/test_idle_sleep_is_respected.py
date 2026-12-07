"""Un sonno che nessuno rispetta non e' un sonno.

Il 7/12/2026 l'utente ha segnalato la notifica in foreground che restava su
senza nessun lavoro dietro. Il sonno per inattivita' c'era gia'
(``KiraLifecycleBridge`` -> ``GatewayService.sleepIfIdle``), ma sei strade
diverse riaccendevano il service pochi minuti dopo e nessuna sapeva del sonno:
boot, watchdog, la sveglia da otto ore, il controllo di WorkManager ogni quarto
d'ora, la rete che torna, il riarmo delle catene.

Questi contratti le fissano tutte. Il Kotlin non gira in CI, quindi si legge il
sorgente - e ``read_code`` toglie commenti e stringhe, cosi' un test non resta
verde per una frase in un KDoc.
"""

from __future__ import annotations

from support.kotlin_source import function_body, read_code, read_source


def _before(body: str, first: str, second: str) -> None:
    assert first in body, f"manca {first!r}"
    assert second in body, f"manca {second!r}"
    assert body.index(first) < body.index(second), f"{first!r} deve venire prima di {second!r}"


def test_the_starter_refuses_to_wake_a_sleeping_gateway() -> None:
    body = function_body(read_code("GatewayStarter"), "ensureUp")
    assert "GatewayQuiet.isAsleep(appContext)" in body
    assert "if (force)" in body
    # Il rifiuto deve stare PRIMA di `startForegroundService`: dopo sarebbe
    # solo un log su un avvio gia' avvenuto.
    _before(body, "GatewayQuiet.isAsleep(appContext)", "startForegroundService(intent)")


def test_the_if_down_variant_honours_the_sleep_too() -> None:
    body = function_body(read_code("GatewayStarter"), "ensureUpIfDown")
    _before(body, "!force && GatewayQuiet.isAsleep(appContext)", "Watchdog.isGatewayAlive")


def test_the_watchdog_stands_down_instead_of_reviving() -> None:
    body = function_body(read_code("Watchdog"), "onAlarm")
    _before(body, "GatewayQuiet.isAsleep(appContext)", "GatewayStarter.ensureUp")


def test_the_alarm_clock_fallback_stands_down_too() -> None:
    body = function_body(read_code("AlarmClockFallback"), "onAlarm")
    _before(body, "GatewayQuiet.isAsleep(appContext)", "GatewayStarter.ensureUpIfDown")


def test_the_periodic_worker_does_nothing_while_she_sleeps() -> None:
    body = function_body(read_code("GatewayWorker"), "doWork")
    _before(body, "GatewayQuiet.isAsleep(applicationContext)", "GatewayStarter.ensureUpIfDown")


def test_boot_rearms_the_next_job_instead_of_starting_the_service() -> None:
    body = function_body(read_code("BootReceiver"), "onReceive")
    _before(body, "GatewayQuiet.rearmNextDue(context", "GatewayStarter.ensureUp(context")
    assert "force = true" in body, "il boot con una scadenza passata deve poter ripartire"


def test_sleeping_persists_the_truth_and_drops_the_safety_nets() -> None:
    body = function_body(read_code("GatewayService"), "sleepIfIdle")
    for needle in ("GatewayQuiet.sleep(", "Watchdog.cancel(", "AlarmClockFallback.cancel("):
        assert needle in body, f"sleepIfIdle non fa {needle}"


def test_a_real_start_clears_the_sleep_and_rearms_the_chains() -> None:
    body = function_body(read_code("GatewayService"), "onStartCommand")
    for needle in ("GatewayQuiet.wake(", "Watchdog.arm(", "AlarmClockFallback.arm("):
        assert needle in body, f"onStartCommand non fa {needle}"


def test_the_user_opening_the_app_always_forces_the_start() -> None:
    assert "force = true" in function_body(read_code("MainActivity"), "startGatewayService")
    app = function_body(read_code("JennyApplication"), "onOpportunisticTrigger")
    # `read_code` azzera i letterali, quindi si verifica la forma: il force
    # dipende dal motivo, cioe' solo una delle due strade puo' forzare.
    assert "force = reason ==" in app, (
        "la rete che torna non e' un motivo per svegliarla; l'app aperta si'"
    )
    assert '"app-foreground"' in read_source("JennyApplication"), "il motivo che forza e' sparito"


def test_a_work_alarm_forces_the_wake() -> None:
    body = function_body(read_code("WakeReceiver"), "onReceive")
    assert "force = true" in body, "una sveglia di lavoro e' il motivo per cui il sonno esiste"


def test_the_sleep_state_is_persisted_not_just_held_in_memory() -> None:
    code = read_code("GatewayQuiet")
    assert "KEY_ASLEEP" in code
    assert "putBoolean(KEY_ASLEEP, true)" in code, "un flag in memoria muore col processo"
    assert "KEY_NEXT_DUE" in code, "senza la scadenza salvata un reboot perde il promemoria"


def test_keep_awake_for_telegram_beats_the_sleep() -> None:
    """L'interruttore acceso: non dorme, e la notifica resta (e' il prezzo)."""
    body = function_body(read_code("GatewayQuiet"), "isAsleep")
    _before(body, "isKeepAwake(context)", "KEY_ASLEEP")
    bridge = function_body(read_code("KiraLifecycle"), "sync")
    _before(bridge, "GatewayQuiet.isKeepAwake(context)", "live.requestSleep(")
    service = function_body(read_code("GatewayService"), "sleepIfIdle")
    _before(service, "GatewayQuiet.isKeepAwake(this)", "GatewayQuiet.sleep(")


def test_the_switch_is_off_until_someone_turns_it_on() -> None:
    code = read_code("GatewayQuiet")
    assert "KEY_KEEP_AWAKE" in code
    # Default `false`: senza, la prima installazione non dormirebbe mai.
    assert 'getBoolean(KEY_KEEP_AWAKE, false)' in code


def test_the_notification_says_why_she_is_still_there() -> None:
    body = function_body(read_code("GatewayService"), "buildNotification")
    _before(body, "GatewayQuiet.isKeepAwake(this)", "R.string.kira_keepawake_title")
    assert "R.string.kira_keepawake_text" in body
