"""La bozza che e' l'unica copia non si cancella.

La regola delle sei ore (`app_tool._ABANDONED_DRAFT_S`) e' nata per le bozze
rimaste dietro a un'app che esiste. Su un'app mai pubblicata la bozza *e'*
l'app: cancellarla non e' ripartire pulito, e' perdere il lavoro (08/12/2026).
"""

from __future__ import annotations

from pathlib import Path

from jenny.agent.tools.app_tool import _draft_is_only_copy


def _draft(workspace: Path, slug: str) -> Path:
    draft = workspace / "apps" / ".drafts" / slug
    draft.mkdir(parents=True)
    (draft / "app.json").write_text('{"slug": "%s"}' % slug, encoding="utf-8")
    return draft


def _live(workspace: Path, slug: str) -> Path:
    live = workspace / "apps" / slug
    live.mkdir(parents=True)
    (live / "app.json").write_text('{"slug": "%s"}' % slug, encoding="utf-8")
    return live


def test_a_draft_with_no_live_app_is_the_only_copy(tmp_path: Path) -> None:
    _draft(tmp_path, "timer")
    assert _draft_is_only_copy(tmp_path, "timer") is True


def test_a_draft_behind_a_live_app_is_not(tmp_path: Path) -> None:
    _draft(tmp_path, "timer")
    _live(tmp_path, "timer")
    assert _draft_is_only_copy(tmp_path, "timer") is False


def test_a_live_folder_without_a_manifest_is_not_a_live_app(tmp_path: Path) -> None:
    """Una pubblicazione a meta' lascia la cartella ma non `app.json`.

    E' il caso che la guardia esiste per prendere: la cartella c'e', l'app no.
    """
    _draft(tmp_path, "timer")
    (tmp_path / "apps" / "timer").mkdir(parents=True)
    assert _draft_is_only_copy(tmp_path, "timer") is True
