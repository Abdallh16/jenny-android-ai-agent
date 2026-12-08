"""Un turno che tace non e' un turno: la mascotte deve tornare a reagire.

Le reazioni (`mascot_mood`) si accettano solo **fuori** da un turno
(`_acceptMood`). La chiusura del turno arriva come frame (`turn_end`,
`goal_status: idle`); se quel frame si perde — o se `turn_end` porta l'id di un
altro turno e `_trackedTurnMatches` lo scarta — la mascotte resta «in un turno»
per sempre, e da li' in poi nessuna reazione passa piu'. Restava solo il
fumetto mentre si scrive (08/12/2026).

Il rimedio e' un orologio, non un altro stato: nessun frame per
`TURN_SILENCE_MS` mentre il turno e' aperto, e il turno si considera finito.
"""

from __future__ import annotations

import re

from support.js_harness import ASSETS

SRC = (ASSETS / "shared" / "jenny-mascot.js").read_text(encoding="utf-8")


def _method(name: str) -> str:
    m = re.search(rf"\n  {re.escape(name)}\([^)]*\) \{{(.*?)\n  \}}\n", SRC, re.S)
    assert m, f"{name} non trovato in jenny-mascot.js"
    return m.group(1)


def test_the_silence_window_exists() -> None:
    assert re.search(r"const TURN_SILENCE_MS = 5 \* 60 \* 1000;", SRC)


def test_every_chat_frame_counts_as_a_sign_of_life() -> None:
    assert "this._noteFrame();" in _method("_handleChatStream")
    assert "this._noteFrame();" in _method("_handleChatSent")


def test_an_open_turn_arms_the_watchdog() -> None:
    assert "_armSilenceWatchdog()" in _method("_handleChatSent")
    stream = _method("_handleChatStream")
    assert "_armSilenceWatchdog()" in stream, "goal_status: running deve armarlo"


def test_silence_closes_the_turn() -> None:
    body = _method("_armSilenceWatchdog")
    assert "TURN_SILENCE_MS" in body
    assert "this._forgetTurnState()" in body, "e' la chiusura che riapre le reazioni"


def test_closing_the_turn_disarms_the_watchdog() -> None:
    assert "_disarmSilenceWatchdog()" in _method("_forgetTurnState")
