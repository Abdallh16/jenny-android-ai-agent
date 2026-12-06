"""La richiesta una-tantum su batteria e sveglie precise, e il sonno in due tempi.

Il Kotlin in CI non gira: qui si tengono fermi i due contratti che il telefono
verificherebbe altrimenti, e che nessun test Python puo' vedere altrimenti.

1. **Una volta sola.** La decisione si scrive in ``JennyPrefs`` *prima* che il
   dialogo compaia. Se la scrittura stesse dopo, un kill a meta' (o un utente
   che chiude l'app mentre il dialogo e' aperto) la trasformerebbe in una
   richiesta a ogni avvio, che e' il modo in cui una cosa utile diventa
   molesta.

2. **Chi spegne chi.** Kotlin decide il sonno e lo *chiede*; Python esegue il
   drain e ritorna; solo allora il service scende. Se il bridge tornasse a
   fermare il service da solo, Python e la WebView resterebbero vivi nel
   processo con i canali aperti: era il sonno che non toglieva la spesa.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from support.kotlin_source import (
    ANDROID_MAIN,
    function_body,
    read_code,
    read_source,
)

STRINGS = ANDROID_MAIN / "res"
POWER_KEYS = {
    "kira_power_title",
    "kira_power_body",
    "kira_power_allow",
    "kira_power_later",
}


def _strings(locale: str) -> dict[str, str]:
    tree = ET.parse(STRINGS / locale / "strings.xml")
    return {node.get("name", ""): (node.text or "") for node in tree.getroot()}


# -- le stringhe: parole normali, e in tutte e due le lingue -----------------


def test_the_ask_is_written_in_plain_words_in_english_and_arabic() -> None:
    english = _strings("values")
    arabic = _strings("values-ar")
    for key in POWER_KEYS:
        assert key in english, key
        assert key in arabic, key
        assert english[key].strip(), key
        assert arabic[key].strip(), key


def test_the_arabic_text_is_arabic() -> None:
    """Una traduzione vuota o copiata dall'inglese passerebbe il test qui sopra."""
    arabic = _strings("values-ar")
    for key in POWER_KEYS:
        assert any("\u0600" <= char <= "\u06ff" for char in arabic[key]), key


def test_the_body_says_what_breaks_without_it() -> None:
    """Il testo deve dire *cosa* peggiora, non solo "concedi un permesso"."""
    body = _strings("values")["kira_power_body"].lower()
    assert "reminders" in body
    assert "battery" in body


# -- il manifest: i due permessi esistono ------------------------------------


def test_the_manifest_declares_both_permissions() -> None:
    manifest = (ANDROID_MAIN / "AndroidManifest.xml").read_text(encoding="utf-8")
    assert "android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS" in manifest
    assert "android.permission.SCHEDULE_EXACT_ALARM" in manifest


# -- una volta sola ---------------------------------------------------------


def test_the_decision_is_written_before_the_dialog_is_shown() -> None:
    code = read_code("KiraPowerAsk")
    body = function_body(code, "maybeAsk")
    asked = body.index("KEY_BATTERY_ASKED, true")
    shown = body.index("showDialog(")
    assert asked < shown, "la scrittura del flag deve precedere il dialogo"


def test_the_second_step_happens_only_after_consent() -> None:
    """Dopo un "non ora" non si apre un'altra schermata di sistema."""
    body = function_body(read_code("KiraPowerAsk"), "maybeAsk")
    assert "KEY_BATTERY_ALLOWED, false" in body
    guard = body.index("KEY_BATTERY_ALLOWED, false")
    step = body.index("askExactAlarm(", guard)
    assert guard < step


def test_the_exact_alarm_step_runs_once_and_only_where_it_exists() -> None:
    body = function_body(read_code("KiraPowerAsk"), "askExactAlarm")
    assert "Build.VERSION_CODES.S" in body
    assert "KEY_EXACT_ASKED, true" in body
    assert body.index("KEY_EXACT_ASKED, true") < body.index("requestExactAlarmPermission(")


def test_nothing_is_asked_before_the_ui_is_there_or_during_onboarding() -> None:
    assert "onboardingOnScreen" in function_body(read_code("KiraPowerAsk"), "maybeAsk")
    main = read_code("MainActivity")
    # Il resume vede il ritorno dalla schermata di sistema; la fine del
    # caricamento e' l'unico punto che sa che c'e' una UI sotto il dialogo.
    assert "KiraPowerAsk.maybeAsk(" in function_body(main, "onResume")
    assert "KiraPowerAsk.maybeAsk(" in function_body(main, "onPageFinished")
    # La pagina dell'onboarding si riconosce dal path: qui serve il letterale,
    # quindi si legge con le stringhe intatte.
    source = read_source("MainActivity")
    at = source.index("fun isOnboardingOnScreen(")
    assert "onboarding.html" in source[at : at + 200]


def test_the_bridge_still_opens_the_same_two_screens() -> None:
    """Il pannello impostazioni non deve avere una seconda copia degli Intent."""
    main = read_code("MainActivity")
    assert "KiraPowerAsk.requestBatteryExemption(" in main
    assert "KiraPowerAsk.requestExactAlarmPermission(" in main
    power = read_code("PowerBridge")
    assert "batteryExemptionIntent(" in power
    assert "exactAlarmIntent(" in power
    assert "ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS" in power
    assert "ACTION_REQUEST_SCHEDULE_EXACT_ALARM" in power


# -- chi spegne chi ---------------------------------------------------------


def test_the_bridge_asks_python_instead_of_stopping_the_service() -> None:
    bridge = read_source("KiraLifecycle")
    assert "requestSleep(" in bridge
    assert "sleepIfIdle(" not in bridge, "il bridge non ferma piu' il service da solo"
    assert "shutdown" in bridge


def test_the_service_only_sleeps_after_python_has_come_back() -> None:
    service = read_code("GatewayService")
    request = function_body(service, "requestSleep")
    assert "sleepRequested = true" in request
    assert "sleepIfIdle(" not in request, "la richiesta non ferma il service"


def test_a_requested_sleep_is_not_a_crash() -> None:
    service = read_code("GatewayService")
    restart = function_body(service, "shouldSelfRestart")
    assert "sleepRequested" in restart
    assert restart.index("sleepRequested") < restart.index("isRunning")


def test_a_real_start_clears_the_request() -> None:
    service = read_code("GatewayService")
    start = function_body(service, "onStartCommand")
    assert "sleepRequested = false" in start


def test_the_fallback_gives_python_a_bounded_time_and_then_gives_up() -> None:
    service = read_code("GatewayService")
    assert "SLEEP_FALLBACK_MS" in service
    fallback = service[service.index("sleepFallback = Runnable") :]
    assert "sleepIfIdle(" in fallback
    assert "SLEEP_FALLBACK_MS" in function_body(service, "requestSleep")
