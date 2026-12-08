"""Gli appunti sono **suoi**: piu' voci, e restano dopo il riavvio.

Chiesto l'08/12/2026: «she should have her own clipboard — a store she copies
into, holding many code snippets, kept across messages and across app
restarts, so she can move them into files later». Qui si fissa che cosa quella
frase vuol dire: un file dentro la cartella dati, piu' di una voce alla volta,
il testo intero (non un'anteprima), e la stessa strada di ``download_file`` per
farla diventare un file vero.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from jenny.agent.tools import clipboard as clipboard_mod
from jenny.agent.tools.clipboard import (
    ClipboardDeleteTool,
    ClipboardExportTool,
    ClipboardListTool,
    ClipboardReadTool,
    ClipboardSaveTool,
    next_free_name,
)
from jenny.security.workspace_access import READONLY_TOOL_REFUSAL


def run(coro):
    return asyncio.run(coro)


def test_what_she_keeps_is_there_after_a_restart(tmp_path: Path) -> None:
    """«Across app restarts»: il riavvio e' un'istanza nuova sullo stesso workspace."""
    out = run(ClipboardSaveTool(tmp_path).execute(
        title="python fetch", text="import httpx\nprint('ciao')", kind="code", source="ai studio",
    ))
    assert "python-fetch" in out

    # Il riavvio: nessun oggetto condiviso, solo la cartella.
    fresh = ClipboardReadTool(tmp_path)
    text = run(fresh.execute(name="python-fetch"))
    assert "import httpx" in text and "print('ciao')" in text
    assert "ai studio" in text

    store = tmp_path / ".jenny" / "clipboard" / "entries.json"
    assert store.is_file(), "le voci stanno in un file, non in memoria"
    saved = json.loads(store.read_text(encoding="utf-8"))
    assert saved["entries"][0]["text"] == "import httpx\nprint('ciao')"


def test_many_entries_at_once_and_only_the_one_named_goes(tmp_path: Path) -> None:
    save = ClipboardSaveTool(tmp_path)
    run(save.execute(title="primo", text="uno"))
    run(save.execute(title="secondo", text="due"))
    run(save.execute(title="terzo", text="tre"))

    listing = run(ClipboardListTool(tmp_path).execute())
    assert "3 entries" in listing
    for name in ("primo", "secondo", "terzo"):
        assert name in listing

    gone = run(ClipboardDeleteTool(tmp_path).execute(name="secondo"))
    assert "secondo" in gone and "2 entries left" in gone
    listing = run(ClipboardListTool(tmp_path).execute())
    assert "secondo" not in listing
    assert "primo" in listing and "terzo" in listing, "le altre voci restano"


def test_saving_the_same_title_replaces_it_and_says_so(tmp_path: Path) -> None:
    save = ClipboardSaveTool(tmp_path)
    run(save.execute(title="snippet", text="vecchio"))
    again = run(save.execute(title="snippet", text="nuovo"))
    assert again.startswith("Updated")
    assert "nuovo" in run(ClipboardReadTool(tmp_path).execute(name="snippet"))
    assert "1 entry" in run(ClipboardListTool(tmp_path).execute())


def test_a_missing_name_says_what_she_has_instead(tmp_path: Path) -> None:
    run(ClipboardSaveTool(tmp_path).execute(title="quello-che-c-e", text="x"))
    out = run(ClipboardReadTool(tmp_path).execute(name="non-esiste"))
    assert out.startswith("Error:") and "quello-che-c-e" in out


def test_a_name_that_is_only_a_beginning_works_when_it_is_unique(tmp_path: Path) -> None:
    run(ClipboardSaveTool(tmp_path).execute(title="payments endpoint", text="https://x.example"))
    assert "payments-endpoint" in run(ClipboardReadTool(tmp_path).execute(name="paym"))


def test_a_link_is_recognised_without_being_told(tmp_path: Path) -> None:
    run(ClipboardSaveTool(tmp_path).execute(title="docs", text="https://example.com/a"))
    assert "link" in run(ClipboardListTool(tmp_path).execute())


def test_an_entry_becomes_a_real_file_on_the_phone(tmp_path: Path) -> None:
    run(ClipboardSaveTool(tmp_path).execute(title="fetch", text="print('x')\n", kind="code"))
    out = run(ClipboardExportTool(tmp_path).execute(name="fetch"))
    assert "fetch" in out and "downloads/" in out
    written = tmp_path / "downloads" / "fetch.txt"
    assert written.is_file()
    assert written.read_text(encoding="utf-8") == "print('x')\n"


def test_the_file_can_be_named(tmp_path: Path) -> None:
    run(ClipboardSaveTool(tmp_path).execute(title="fetch", text="print('x')", kind="code"))
    run(ClipboardExportTool(tmp_path).execute(name="fetch", filename="fetch.py"))
    assert (tmp_path / "downloads" / "fetch.py").is_file()


def test_nothing_is_written_in_a_read_only_turn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clipboard_mod, "current_turn_is_readonly", lambda: True)
    out = run(ClipboardSaveTool(tmp_path).execute(title="x", text="y"))
    assert out == READONLY_TOOL_REFUSAL
    assert not (tmp_path / ".jenny" / "clipboard" / "entries.json").exists()


def test_an_empty_entry_is_refused(tmp_path: Path) -> None:
    assert run(ClipboardSaveTool(tmp_path).execute(title="vuoto", text="   ")).startswith("Error:")


def test_the_second_code_from_a_page_does_not_overwrite_the_first(tmp_path: Path) -> None:
    assert next_free_name(tmp_path, "code") == "code"
    run(ClipboardSaveTool(tmp_path).execute(title="code", text="primo"))
    assert next_free_name(tmp_path, "code") == "code-2"
