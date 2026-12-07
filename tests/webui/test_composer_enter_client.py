"""L'invio scrive a capo; manda solo il bottone accanto al campo.

Detto dall'utente l'08/12/2026, e per due giri l'avevamo letto male («زرار
المسافه» era il tasto invio, «اللي بينزل على سطر تاني»): un campo dove invio
spedisce non lascia scrivere un messaggio su due righe, e su un telefono il
tasto invio e' quello che il pollice trova per primo. La regola vale in tutte e
tre le superfici in cui si scrive a Kira: la casa, la chat del cassetto e la
chat flottante nativa.

Un test jsdom non copre il gesto (jsdom non simula la tastiera dell'IME), quindi
il contratto si legge nel sorgente, come per il lato della mascotte.
"""

from __future__ import annotations

from support.js_harness import UI
from support.kotlin_source import ANDROID_SRC, read_source

UI_ASSETS = UI / "assets"


def test_the_composer_has_no_enter_to_send_handler() -> None:
    for name in ("home-app.js", "mobile-chat.js"):
        src = (UI_ASSETS / name).read_text(encoding="utf-8")
        assert "this.input.addEventListener('keydown'" not in src, name


def test_the_ime_promises_a_newline_and_not_a_send() -> None:
    html = (UI / "index.html").read_text(encoding="utf-8")
    assert 'id="home-input"' in html
    assert 'enterkeyhint="enter"' in html
    assert 'enterkeyhint="send"' not in html

    floating = read_source(ANDROID_SRC / "FloatingOverlayController.kt")
    assert "EditorInfo.IME_ACTION_SEND" not in floating
    assert "EditorInfo.IME_FLAG_NO_ENTER_ACTION" in floating


def test_the_button_beside_the_field_is_the_only_sender() -> None:
    home = (UI_ASSETS / "home-app.js").read_text(encoding="utf-8")
    assert "this.send.addEventListener('click'" in home
    chat = (UI_ASSETS / "mobile-chat.js").read_text(encoding="utf-8")
    assert "this.sendBtn.addEventListener('click'" in chat
