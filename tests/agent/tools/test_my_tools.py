"""«قوليلي أدواتك» deve avere una risposta vera.

Il 7/12/2026 lei rispondeva dall'idea che aveva di se': diceva che il browser
era spento mentre il suo registro non aveva nessun ``browser_*`` (scope
``orchestrator``). La lista che serve e' quella viva del registry.
"""

from __future__ import annotations

import asyncio

from jenny.agent.tools.context import bind_turn_tools, reset_turn_tools
from jenny.agent.tools.introspect import MyToolsTool


class _Registry:
    def __init__(self, names: list[str]) -> None:
        self.tool_names = names


def _run(tool: MyToolsTool) -> str:
    return asyncio.run(tool.execute())


def test_it_lists_the_real_registry() -> None:
    tool = MyToolsTool(_Registry(["message", "browser_open", "browser_watch", "chrome_open"]))
    out = _run(tool)
    assert "4 tools in this run" in out
    assert "browser_open" in out and "browser_watch" in out
    assert "Browser: browser_open, browser_watch" in out


def test_it_says_out_loud_when_the_browser_is_missing() -> None:
    """Il caso che ha causato il difetto: c'e' chrome_*, non c'e' browser_*."""
    out = _run(MyToolsTool(_Registry(["chrome_open", "message"])))
    assert "No browser_* tools in this run." in out


def test_no_registry_is_an_answer_not_a_crash() -> None:
    assert "No tools are registered" in _run(MyToolsTool(None))


def test_the_turn_view_wins_over_the_shared_registry() -> None:
    """La vista del turno, non il registro: li' i tool nascosti ci sono ancora.

    Il registro del loop e' uno per tutte le sessioni; in un quaderno 23
    strumenti su 42 sono nascosti. Elencarli faceva promettere al modello cose
    che a runtime rispondevano «Not from here» (07/12/2026).
    """
    tool = MyToolsTool(_Registry(["message", "recall_history", "app_note_add"]))
    token = bind_turn_tools(["message", "browser_open"])
    try:
        out = _run(tool)
    finally:
        reset_turn_tools(token)

    assert "2 tools in this run" in out
    assert "browser_open" in out
    assert "recall_history" not in out and "app_note_add" not in out


def test_it_is_available_in_every_scope_that_can_ask() -> None:
    assert MyToolsTool._scopes >= {"core", "orchestrator", "subagent"}
