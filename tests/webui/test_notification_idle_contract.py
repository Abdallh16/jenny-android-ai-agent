"""La notifica non puo' dire «sta lavorando» quando nessuno parla piu'.

La segnalazione dell'utente era uno screenshot della tendina con la frase del
lavoro in corso mentre lei non faceva niente. Contare solo gli aiutanti davvero
vivi ne ha tolto una causa; questa e' l'altra strada della stessa bugia: se il
ponte tace (Python fermo, morto, ponte assente) la notifica deve scendere a
«in riposo» da sola.

Il comportamento vero sta in Kotlin, che in CI non gira: qui si fissa la forma
del codice che lo realizza — il silenzio misurato, il momento in cui si
rintuzza, e il ramo che riporta la notifica in riposo. Letto con
``read_code``: i commenti non contano come rami.
"""

from __future__ import annotations

import re

from support.kotlin_source import ANDROID_MAIN, read_code

SERVICE = ANDROID_MAIN / "java" / "com" / "flagdizero" / "jenny" / "GatewayService.kt"


def _code() -> str:
    return read_code(SERVICE)


def _body(code: str, header: str) -> str:
    """Il corpo di un blocco che comincia con *header*, graffe comprese."""
    start = code.index(header)
    depth = 0
    for index in range(start, len(code)):
        char = code[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return code[start:index + 1]
    raise AssertionError(f"graffe non chiuse dopo {header}")


def test_the_silence_is_measured_and_bounded() -> None:
    code = _code()
    match = re.search(r"STALE_WORKING_MS\s*=\s*(\d+)\s*\*\s*60_000L", code)
    assert match, "manca la soglia del silenzio, in minuti"
    minutes = int(match.group(1))
    assert 5 <= minutes <= 30, (
        f"{minutes} minuti: sotto i 5 un giro lento fa lampeggiare la notifica, "
        "sopra i 30 resta la bugia che l'utente ha fotografato"
    )


def test_every_tick_counts_as_the_bridge_still_talking() -> None:
    """Anche un giro che ripete lo stesso stato e' il ponte che parla.

    Il rintuzzo sta **prima** del ritorno anticipato: dopo, un turno lungo con
    lo stesso stato non rintuzzerebbe mai e la notifica scenderebbe da sola
    mentre lei lavora.
    """
    body = _body(_code(), "fun setWorking(")
    heard = body.index("noteHeard()")
    early_return = body.index("if (workingNotification == working")
    assert heard < early_return


def test_hearing_something_resets_the_clock_and_rearms_the_check() -> None:
    body = _body(_code(), "private fun noteHeard()")
    assert "lastHeardMs = SystemClock.elapsedRealtime()" in body
    assert "removeCallbacks(workingStaleCheck)" in body
    assert "postDelayed(workingStaleCheck, STALE_WORKING_MS)" in body


def test_the_check_drops_the_notification_out_of_working() -> None:
    body = _body(_code(), "private val workingStaleCheck")
    assert "workingNotification = false" in body
    assert "buildNotification()" in body
    # Non spegne il service: quello resta una decisione del ciclo di vita, che
    # sa anche delle scadenze.
    assert "stopSelf()" not in body


def test_the_check_does_not_outlive_the_service() -> None:
    body = _body(_code(), "override fun onDestroy()")
    assert "removeCallbacks(workingStaleCheck)" in body
