"""Il registro dei tool: una riga per chiamata, senza segreti."""

from __future__ import annotations

import json

import pytest

from jenny.config.paths import set_workspace_dir
from jenny.runtime import audit


@pytest.fixture(autouse=True)
def _home(tmp_path):
    set_workspace_dir(str(tmp_path))
    yield tmp_path
    set_workspace_dir("")


def _lines() -> list[dict]:
    path = audit._path()
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_a_call_is_one_line_with_time_tool_and_outcome(_home) -> None:
    audit.record("file_move", {"source": "a.txt", "destination": "notes/a.txt"}, ok=True, ms=12)
    line = _lines()[0]
    assert line["tool"] == "file_move"
    assert line["ok"] is True
    assert line["ms"] == 12
    assert line["args"]["source"] == "a.txt"
    assert line["ts"] > 0


def test_secrets_never_reach_the_file(_home) -> None:
    audit.record("browser_type", {"ref": "e3", "text": "hunter2", "password": "hunter2",
                                  "apiKey": "sk-1", "headers": {"authorization": "Bearer x"}})
    args = _lines()[0]["args"]
    assert args["password"] == "***"
    assert args["apiKey"] == "***"
    assert args["headers"]["authorization"] == "***"
    assert args["ref"] == "e3"


def test_a_long_value_is_cut(_home) -> None:
    audit.record("write_file", {"content": "x" * 5000})
    value = _lines()[0]["args"]["content"]
    assert len(value) <= audit.MAX_VALUE + 1


def test_recent_is_newest_first(_home) -> None:
    audit.record("first", {})
    audit.record("second", {})
    assert [e["tool"] for e in audit.recent(10)] == ["second", "first"]


def test_rotation_keeps_two_files(_home, monkeypatch) -> None:
    monkeypatch.setattr(audit, "MAX_BYTES", 400)
    for i in range(40):
        audit.record(f"tool-{i}", {"i": i})
    assert audit._path().exists()
    assert audit._path(audit.AUDIT_ROTATED).exists()
    tools = {e["tool"] for e in audit.recent(audit.MAX_ENTRIES)}
    assert "tool-39" in tools


def test_a_broken_write_does_not_raise(_home, monkeypatch) -> None:
    def boom(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(audit.Path, "open", boom, raising=False)
    audit.record("x", {})  # non deve sollevare
