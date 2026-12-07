"""Il «Rifalla» taglia anche il verbale (``webui.transcript_store.rewind_last_turn``).

La sessione non basta: la chat a schermo rilegge il **verbale**. Se il turno
tolto resta li', la vecchia risposta torna sotto la nuova al primo ricaricamento
e il pulsante ha mentito.
"""

from __future__ import annotations

import pytest

from jenny import db as jdb
from jenny.webui import transcript_store as store

KEY = "websocket:chat-1"


@pytest.fixture(autouse=True)
def _workspace(tmp_path, monkeypatch):
    monkeypatch.setattr("jenny.config.paths.get_data_dir", lambda: tmp_path)
    yield
    jdb.close_all()


def _turn(question: str, answer: str) -> None:
    store.append_transcript_object(KEY, {"event": "user", "chat_id": "chat-1", "text": question})
    store.append_transcript_object(KEY, {"event": "message", "text": answer})
    store.append_transcript_object(KEY, {"event": "turn_end"})


def test_the_last_turn_falls_and_the_earlier_ones_stay() -> None:
    _turn("prima", "risposta prima")
    _turn("seconda", "risposta seconda")

    assert store.rewind_last_turn(KEY) == 3

    texts = [line.get("text") for line in store.read_transcript_lines(KEY) if line.get("text")]
    assert texts == ["prima", "risposta prima"]


def test_the_redone_turn_reuses_the_number_of_the_one_it_replaced() -> None:
    """Il turno rifatto e' lo stesso turno: la cronologia resta una fila di turni
    chiusi, senza un buco nel mezzo."""
    _turn("prima", "risposta prima")
    _turn("seconda", "risposta seconda")
    store.rewind_last_turn(KEY)

    store.append_transcript_object(KEY, {"event": "user", "chat_id": "chat-1", "text": "seconda"})

    turns = [turn for turn, _record in store._rows("key = ?", (KEY,))]
    assert turns[-1] == 1


def test_an_empty_transcript_is_not_an_error() -> None:
    assert store.rewind_last_turn(KEY) == 0


def test_the_revision_moves_so_an_open_window_reloads() -> None:
    _turn("prima", "risposta prima")
    before = store.transcript_revision(KEY)
    store.rewind_last_turn(KEY)
    assert store.transcript_revision(KEY) != before
