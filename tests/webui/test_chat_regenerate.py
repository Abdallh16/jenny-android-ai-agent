"""«Rifalla»: togliere l'ultima risposta dalla sessione (``webui.chat_regenerate``).

Il punto del test non è che il testo torni, è che la vecchia risposta **non
resti** nella storia: se resta, il modello la rilegge e la nuova risposta è una
continuazione della prima. E che un rifiuto non lasci mezzo turno sul disco.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from jenny import db as jdb
from jenny.agent import turn_work
from jenny.bus.events import WEBUI_TURN_METADATA_KEY
from jenny.session.keys import session_key_for_channel
from jenny.webui import chat_regenerate as regen

CHAT = "chat-1"


class _Sessions:
    """Il minimo di ``SessionManager`` che serve: la sessione e i salvataggi."""

    def __init__(self, messages: list[dict]) -> None:
        self.session = SimpleNamespace(key="", messages=messages, updated_at=0.0)
        self.saves = 0
        self.keys: list[str] = []

    def get_or_create(self, key: str):
        self.keys.append(key)
        self.session.key = key
        return self.session

    def save(self, session) -> None:
        self.saves += 1


def _user(text: str) -> dict:
    return {"role": "user", "content": text}


def _assistant(text: str, turn: str | None = None) -> dict:
    message: dict = {"role": "assistant", "content": text}
    if turn:
        message["metadata"] = {WEBUI_TURN_METADATA_KEY: turn}
    return message


@pytest.fixture(autouse=True)
def _close_databases():
    yield
    jdb.close_all()


@pytest.fixture
def root(tmp_path: Path) -> Path:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    return workspace


def test_the_last_exchange_is_what_falls(root: Path) -> None:
    sessions = _Sessions([
        {"role": "system", "content": "sei Kira"},
        _user("prima"),
        _assistant("prima risposta", "t-1"),
        _user("e adesso?"),
        _assistant("adesso risposta", "t-2"),
    ])

    out = regen.drop_last_turn(sessions, root, CHAT)

    assert out.text == "e adesso?"
    assert out.turns == ["t-2"]
    assert out.dropped == 2
    assert sessions.saves == 1
    assert [m["content"] for m in sessions.session.messages] == [
        "sei Kira", "prima", "prima risposta",
    ]


def test_the_question_alone_is_not_a_turn_to_redo(root: Path) -> None:
    """Un turno interrotto non si rigenera: togliere la domanda lascerebbe il vuoto."""
    sessions = _Sessions([_user("prima"), _assistant("risposta", "t-1"), _user("e adesso?")])

    with pytest.raises(regen.RegenerateRefused) as caught:
        regen.drop_last_turn(sessions, root, CHAT)

    assert caught.value.code == "nothing"
    assert sessions.saves == 0
    assert len(sessions.session.messages) == 3


def test_a_busy_chat_is_left_alone(root: Path) -> None:
    sessions = _Sessions([_user("domanda"), _assistant("risposta", "t-1")])
    key = session_key_for_channel("websocket", CHAT)

    with pytest.raises(regen.RegenerateRefused) as caught:
        regen.drop_last_turn(sessions, root, CHAT, busy=(key,))

    assert caught.value.code == "busy"
    assert sessions.saves == 0


def test_an_answer_that_did_something_asks_for_undo_first(root: Path) -> None:
    """Rifare un turno che ha creato un promemoria lo creerebbe due volte."""
    turn = "t-1700000000-abc"
    ref = turn_work.ref_for(root, turn, session=f"websocket:{CHAT}", chat=f"websocket:{CHAT}")
    with turn_work.bound(ref):
        turn_work.note_job("job-1", "acqua")
    assert turn_work.read_row(root, turn) is not None

    sessions = _Sessions([_user("domanda"), _assistant("risposta", turn)])
    with pytest.raises(regen.RegenerateRefused) as caught:
        regen.drop_last_turn(sessions, root, CHAT)

    assert caught.value.code == "work"
    assert sessions.saves == 0
    assert len(sessions.session.messages) == 2


def test_a_command_is_not_the_question(root: Path) -> None:
    """Le righe dei comandi stanno nella storia ma non sono una domanda.

    E cadono con lo scambio: resterebbero appiccicate prima della risposta
    rifatta, che il modello leggerebbe come l'ultima cosa detta dall'utente.
    """
    sessions = _Sessions([
        _user("prima"),
        _assistant("risposta", "t-1"),
        _user("e adesso?"),
        _assistant("adesso risposta", "t-2"),
        {"role": "user", "content": "/model", "_command": True},
    ])

    out = regen.drop_last_turn(sessions, root, CHAT)

    assert out.text == "e adesso?"
    assert [m["content"] for m in sessions.session.messages] == ["prima", "risposta"]


def test_turn_ids_come_once_e_only_from_metadata() -> None:
    messages = [
        _assistant("a", "t-1"),
        _assistant("b", "t-1"),
        _assistant("c"),
        {"role": "user", "content": "x", "metadata": {WEBUI_TURN_METADATA_KEY: "t-2"}},
    ]

    assert regen.turn_ids(messages) == ["t-1", "t-2"]


def test_a_question_with_no_text_is_refused(root: Path) -> None:
    sessions = _Sessions([{"role": "user", "content": "  "}, _assistant("risposta", "t-1")])

    with pytest.raises(regen.RegenerateRefused) as caught:
        regen.drop_last_turn(sessions, root, CHAT)

    assert caught.value.code == "nothing"
    assert sessions.saves == 0
