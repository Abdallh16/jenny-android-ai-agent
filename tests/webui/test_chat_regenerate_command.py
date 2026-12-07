"""``chat.regenerate``: il «Rifalla» che arriva dal pulsante accanto a Copia.

Due cose che si sbagliano in silenzio, e che quindi si guardano qui: il verbale
tagliato insieme alla sessione (se no la vecchia risposta torna a schermo al
ricaricamento), e i rifiuti che devono uscire **senza** aver toccato niente.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from jenny import db as jdb
from jenny.bus.events import WEBUI_TURN_METADATA_KEY
from jenny.session.keys import session_key_for_channel, webui_transcript_key
from jenny.webui import transcript_store as store
from jenny.webui.chat_regenerate_commands import chat_regenerate
from jenny.webui.commands import CommandError

CHAT = "chat-1"


class _Sessions:
    def __init__(self, messages: list[dict]) -> None:
        self.session = SimpleNamespace(key="", messages=messages, updated_at=0.0)
        self.saves = 0

    def get_or_create(self, key: str):
        self.session.key = key
        return self.session

    def save(self, session) -> None:
        self.saves += 1


@pytest.fixture(autouse=True)
def _workspace(tmp_path, monkeypatch):
    monkeypatch.setattr("jenny.config.paths.get_data_dir", lambda: tmp_path)
    yield
    jdb.close_all()


def _ctx(sessions, root: Path, busy: tuple[str, ...] = ()) -> SimpleNamespace:
    return SimpleNamespace(
        session_manager=sessions,
        get_workspace_root=lambda: root,
        busy_session_keys=lambda: busy,
    )


def _turn_in_transcript(question: str, answer: str) -> None:
    key = webui_transcript_key(CHAT)
    store.append_transcript_object(key, {"event": "user", "chat_id": CHAT, "text": question})
    store.append_transcript_object(key, {"event": "message", "text": answer})
    store.append_transcript_object(key, {"event": "turn_end"})


def _messages() -> list[dict]:
    return [
        {"role": "user", "content": "prima"},
        {"role": "assistant", "content": "risposta prima"},
        {"role": "user", "content": "seconda"},
        {
            "role": "assistant",
            "content": "risposta seconda",
            "metadata": {WEBUI_TURN_METADATA_KEY: "turn-2"},
        },
    ]


@pytest.mark.asyncio
async def test_it_drops_the_turn_from_the_session_and_from_the_transcript(tmp_path: Path) -> None:
    sessions = _Sessions(_messages())
    _turn_in_transcript("prima", "risposta prima")
    _turn_in_transcript("seconda", "risposta seconda")

    out = await chat_regenerate(_ctx(sessions, tmp_path), {"chat_id": CHAT})

    assert out["text"] == "seconda"
    assert out["dropped"] == 2
    assert [m["content"] for m in sessions.session.messages] == ["prima", "risposta prima"]
    texts = [
        line.get("text")
        for line in store.read_transcript_lines(webui_transcript_key(CHAT))
        if line.get("text")
    ]
    assert texts == ["prima", "risposta prima"]


@pytest.mark.asyncio
async def test_a_refusal_leaves_the_transcript_alone(tmp_path: Path) -> None:
    sessions = _Sessions(_messages())
    _turn_in_transcript("prima", "risposta prima")
    _turn_in_transcript("seconda", "risposta seconda")
    key = session_key_for_channel("websocket", CHAT)

    with pytest.raises(CommandError) as caught:
        await chat_regenerate(_ctx(sessions, tmp_path, busy=(key,)), {"chat_id": CHAT})

    assert caught.value.code == "busy"
    assert len(store.read_transcript_lines(webui_transcript_key(CHAT))) == 6
    assert sessions.saves == 0


@pytest.mark.asyncio
async def test_nothing_to_redo_is_its_own_code(tmp_path: Path) -> None:
    sessions = _Sessions([{"role": "user", "content": "e adesso?"}])
    with pytest.raises(CommandError) as caught:
        await chat_regenerate(_ctx(sessions, tmp_path), {"chat_id": CHAT})
    assert caught.value.code == "nothing"


@pytest.mark.asyncio
async def test_without_a_session_manager_it_says_unavailable(tmp_path: Path) -> None:
    ctx = SimpleNamespace(
        session_manager=None,
        get_workspace_root=lambda: tmp_path,
        busy_session_keys=lambda: (),
    )
    with pytest.raises(CommandError) as caught:
        await chat_regenerate(ctx, {"chat_id": CHAT})
    assert caught.value.code == "unavailable"


@pytest.mark.asyncio
async def test_the_chat_id_is_required(tmp_path: Path) -> None:
    sessions = _Sessions(_messages())
    with pytest.raises(CommandError) as caught:
        await chat_regenerate(_ctx(sessions, tmp_path), {})
    assert caught.value.code == "bad_request"
