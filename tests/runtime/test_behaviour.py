"""«سلوكها»: le righe che scrive lui, e come entrano nel prompt."""

from __future__ import annotations

from datetime import datetime

import pytest

from jenny.config.paths import set_workspace_dir
from jenny.runtime import behaviour


@pytest.fixture(autouse=True)
def _home(tmp_path):
    set_workspace_dir(str(tmp_path))
    yield tmp_path
    set_workspace_dir("")


def test_an_empty_file_gives_nothing_to_the_prompt(_home) -> None:
    assert behaviour.entries() == []
    assert behaviour.read_for_prompt() == ""


def test_a_line_keeps_its_date_and_reaches_the_prompt(_home) -> None:
    added = behaviour.add("لما أقول خلّص، اقفلي الشات", now=datetime(2026, 12, 7, 8, 20))
    assert added == {"at": "2026-12-07 08:20", "text": "لما أقول خلّص، اقفلي الشات"}
    prompt = behaviour.read_for_prompt()
    assert "2026-12-07 08:20" in prompt
    assert "اقفلي الشات" in prompt


def test_the_order_is_the_order_he_wrote_them(_home) -> None:
    behaviour.add("first")
    behaviour.add("second")
    assert [e["text"] for e in behaviour.entries()] == ["first", "second"]


def test_undo_removes_the_last_one_only(_home) -> None:
    behaviour.add("first")
    behaviour.add("second")
    assert behaviour.undo_last() is True
    assert [e["text"] for e in behaviour.entries()] == ["first"]
    assert behaviour.undo_last() is True
    assert behaviour.undo_last() is False


def test_clear_empties_the_list_but_keeps_the_file(_home) -> None:
    behaviour.add("something")
    behaviour.clear()
    assert behaviour.entries() == []
    assert behaviour.path().exists()


def test_a_multi_line_paste_stays_one_entry(_home) -> None:
    behaviour.add("first line\nsecond line")
    assert [e["text"] for e in behaviour.entries()] == ["first line second line"]


def test_empty_text_is_not_an_entry(_home) -> None:
    assert behaviour.add("   ") is None
    assert behaviour.entries() == []


def test_the_file_does_not_grow_forever(_home) -> None:
    for i in range(behaviour.MAX_ENTRIES + 5):
        behaviour.add(f"line {i}")
    items = behaviour.entries()
    assert len(items) == behaviour.MAX_ENTRIES
    assert items[-1]["text"] == f"line {behaviour.MAX_ENTRIES + 4}"
