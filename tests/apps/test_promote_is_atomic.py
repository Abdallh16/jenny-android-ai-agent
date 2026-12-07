"""La pubblicazione di un'app non lascia mai un albero misto.

Fino all'08/12/2026 `promote_draft` scriveva i file dentro l'app viva uno per
uno, `app.json` per primo: un processo ucciso a metà lasciava il manifest nuovo
con la schermata vecchia, o mezza. Qui la versione nuova si compone accanto e
prende il posto della vecchia con due `os.replace`.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from jenny.apps import drafts
from jenny.apps.manifest import scan_apps

MANIFEST = {
    "slug": "timer",
    "title": "Timer",
    "summary": "un timer",
    "card": {"title": "Timer", "subtitle": "5 minuti"},
}


def _draft(workspace: Path, slug: str = "timer", screen: str = "<p>nuovo</p>") -> Path:
    d = drafts.draft_dir(workspace, slug)
    (d / "app").mkdir(parents=True, exist_ok=True)
    (d / "app.json").write_text(json.dumps(MANIFEST), encoding="utf-8")
    (d / "run.py").write_text("print('ok')\n", encoding="utf-8")
    (d / "app" / "index.html").write_text(screen, encoding="utf-8")
    return d


def _live(workspace: Path, slug: str = "timer") -> Path:
    live = drafts.app_dir(workspace, slug)
    (live / "app").mkdir(parents=True, exist_ok=True)
    (live / "data").mkdir(parents=True, exist_ok=True)
    (live / "app.json").write_text(json.dumps(MANIFEST), encoding="utf-8")
    (live / "app" / "index.html").write_text("<p>vecchio</p>", encoding="utf-8")
    (live / "data" / "righe.json").write_text("[]", encoding="utf-8")
    return live


def test_the_new_version_takes_the_old_ones_place_and_keeps_its_data(tmp_path: Path) -> None:
    live = _live(tmp_path)
    _draft(tmp_path)
    drafts.promote_draft(tmp_path, "timer")
    assert (live / "app" / "index.html").read_text(encoding="utf-8") == "<p>nuovo</p>"
    assert (live / "data" / "righe.json").read_text(encoding="utf-8") == "[]"
    assert not drafts.draft_dir(tmp_path, "timer").exists()
    assert not (tmp_path / "apps" / ".timer.new").exists()
    assert not (tmp_path / "apps" / ".timer.old").exists()


def test_a_failure_halfway_leaves_the_old_app_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    live = _live(tmp_path)
    _draft(tmp_path)

    def _boom(*_a: object, **_k: object) -> None:
        raise OSError("disco pieno")

    monkeypatch.setattr(drafts, "_copy_dir", _boom)
    with pytest.raises(OSError):
        drafts.promote_draft(tmp_path, "timer")
    # La versione di prima è ancora lì, intera, e non resta roba a metà.
    assert (live / "app" / "index.html").read_text(encoding="utf-8") == "<p>vecchio</p>"
    assert (live / "data" / "righe.json").is_file()
    assert not (tmp_path / "apps" / ".timer.new").exists()


def test_a_promotion_killed_between_the_two_swaps_is_repaired(tmp_path: Path) -> None:
    live = _live(tmp_path)
    # Il momento peggiore: la vecchia è in `.old`, la nuova in `.new`, l'app
    # non c'è.
    (tmp_path / "apps" / ".timer.old").mkdir()
    (tmp_path / "apps" / ".timer.old" / "app.json").write_text(json.dumps(MANIFEST))
    (tmp_path / "apps" / ".timer.old" / "app").mkdir()
    (tmp_path / "apps" / ".timer.old" / "app" / "index.html").write_text("<p>vecchio</p>")
    shutil.rmtree(live)
    assert not live.exists()
    assert [app.slug for app in scan_apps(tmp_path)] == ["timer"]
    assert live.is_dir()
    assert not (tmp_path / "apps" / ".timer.old").exists()
