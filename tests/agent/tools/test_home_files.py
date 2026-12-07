"""La casa: il confine, il cestino, e quel che non si tocca."""

from __future__ import annotations

import asyncio
import os
import time

import pytest

from jenny.agent.tools import home_files
from jenny.config.paths import set_workspace_dir


@pytest.fixture(autouse=True)
def _home(tmp_path):
    set_workspace_dir(str(tmp_path))
    yield tmp_path
    set_workspace_dir("")


def test_a_path_inside_home_resolves(_home) -> None:
    assert home_files._resolve("notes/a.txt") == (_home / "notes/a.txt").resolve()


def test_a_path_that_climbs_out_is_refused(_home) -> None:
    with pytest.raises(home_files.HomePathError):
        home_files._resolve("../../etc/passwd")


def test_a_protected_file_cannot_be_deleted(_home) -> None:
    (_home / "SOUL.md").write_text("who she is", encoding="utf-8")
    with pytest.raises(home_files.HomePathError):
        home_files._refuse_if_protected((_home / "SOUL.md").resolve())


def test_delete_moves_to_the_trash_and_records_where_it_came_from(_home) -> None:
    (_home / "notes").mkdir()
    target = _home / "notes" / "old.txt"
    target.write_text("hello", encoding="utf-8")
    out = asyncio.run(home_files.FileDeleteTool().execute(path="notes/old.txt"))
    assert "trash" in out
    assert not target.exists()
    moved = list((_home / ".trash").rglob("*.txt"))
    assert len(moved) == 1
    where = moved[0].parent / f"{moved[0].name}.where"
    assert where.read_text(encoding="utf-8").strip() == str(target)


def test_the_trash_sweeps_what_is_older_than_thirty_days(_home) -> None:
    (_home / ".trash").mkdir()
    old = _home / ".trash" / "2000-01-01" / "x.txt"
    old.parent.mkdir(parents=True)
    old.write_text("x", encoding="utf-8")
    # La data che conta e' quella della cartella del giorno (mtime), non il nome.
    stale = time.time() - (home_files.TRASH_KEEP_DAYS + 5) * 86400
    os.utime(old.parent, (stale, stale))
    assert home_files.sweep_trash() == 1
    assert not old.exists()


def test_ensure_home_creates_the_folders_once(_home) -> None:
    created = home_files.ensure_home()
    assert set(created) == {"tools", "notes", "images", home_files.TRASH_DIR}
    assert home_files.ensure_home() == []


def test_all_files_is_off_without_android(_home) -> None:
    assert home_files.all_files_enabled() is False
    assert home_files.roots() == [(_home).resolve()]


def test_save_page_text_refuses_a_non_http_address(_home) -> None:
    out = asyncio.run(home_files.SavePageTextTool().execute(url="file:///etc/passwd"))
    assert out.startswith("Error:")


def test_save_page_text_writes_the_readable_text_into_notes(_home, monkeypatch) -> None:
    html = "<html><body><nav>menu</nav><article><p>" + ("real text " * 40) + "</p></article></body></html>"

    class _Response:
        text = html

        def raise_for_status(self) -> None:
            return None

    class _Client:
        def __init__(self, *a, **k) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a) -> None:
            return None

        async def get(self, *a, **k):
            return _Response()

    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    out = asyncio.run(
        home_files.SavePageTextTool().execute(url="https://example.com/a/b")
    )
    assert "notes/example-com-" in out
    saved = list((_home / "notes").glob("*.md"))
    assert len(saved) == 1
    assert "real text" in saved[0].read_text(encoding="utf-8")
