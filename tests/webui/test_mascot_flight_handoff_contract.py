"""Il passaggio di consegne del volo: mai un fotogramma senza nessuna delle due.

L'arte del volo vive nel palco, che da ferma e' `GONE`; la finestra di lei si
spegne quando l'arte la sostituisce. La regola e' quella, e il difetto del
08/12/2026 e' che la seconda meta' poteva arrivare prima della prima: «cade e
sparisce in un battito di ciglio, poi e' parcheggiata».

Qui si fissa la forma che lo rende impossibile, senza poter accendere un
telefono:

- il passaggio vuole **due** prove (palco disegnato *e* un fotogramma del volo
  consegnato), non una;
- se lo sprite manca non si vola: si resta parcheggiate, mai un'arte vuota che
  si muove da sola;
- un fotogramma non azzera mai il bitmap gia' a schermo.
"""

from __future__ import annotations

from support.kotlin_source import function_body, read_source

CODE = read_source("FloatingOverlayController")


def test_the_handoff_wants_both_signals() -> None:
    body = function_body(CODE, "maybeHideMascotForFlight")
    assert "flightStageDrawn" in body, "il palco deve aver disegnato"
    assert "flightFrames" in body, "il volo deve aver consegnato un fotogramma"
    assert "column?.visibility = View.INVISIBLE" in body


def test_both_callers_reach_the_handoff() -> None:
    start = function_body(CODE, "startFlight")
    draw = function_body(CODE, "drawFlight")
    assert "afterStageDrawn" in start
    assert "maybeHideMascotForFlight()" in start
    assert "maybeHideMascotForFlight()" in draw


def test_a_flight_frame_never_blanks_the_art() -> None:
    body = function_body(CODE, "drawFlight")
    assert "setImageBitmap(sprite(name))" not in body, "un bitmap nullo svuota la vista"
    assert "sprite(name)?.let" in body


def test_without_the_hang_sprite_she_stays_parked() -> None:
    body = function_body(CODE, "startFlight")
    assert 'val hang = sprite("jenny-hang")' in body
    assert "if (hang == null)" in body


def test_the_sprite_has_a_minimum_size() -> None:
    """Il campionamento si ferma a 96 px: sotto, l'arte e' invisibile."""
    body = function_body(CODE, "sprite")
    assert "sample < 8" in body
