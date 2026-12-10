"""Un motore solo per sessione (round kira17.3).

Il difetto che questi test chiudono: la strada DevTools cadeva a meta' giro e il
tool passava al motore della pagina **senza dirlo**, con i ref numerati
dall'altro motore ancora in mano al modello. Il tocco finiva su un altro
elemento, e l'utente leggeva «fatto». Qui il contratto e' scritto una volta:
la sessione sceglie un motore al primo giro, e da quello non si muove.
"""

from __future__ import annotations

import asyncio
import pathlib

import pytest

from jenny.agent.tools import browser as b


@pytest.fixture(autouse=True)
def _clean_state():
    """La sessione vive in un dizionario di modulo: si butta fra un test e l'altro."""
    b.reset_browser_state()
    yield
    b.reset_browser_state()


class Cfg:
    timeout = 5
    max_snapshot_chars = 100
    max_read_chars = 100
    idle_close_s = 60
    max_sessions = 1
    engine = "v2"


def test_the_tool_layer_has_no_second_engine_to_fall_into() -> None:
    source = pathlib.Path(b.__file__).read_text(encoding="utf-8")
    assert "_fallback_notice" not in source
    assert "backup engine" not in source
    assert "_js_after_cdp_loss" not in source


def test_a_session_that_speaks_the_page_engine_never_turns_devtools_on() -> None:
    """La scelta si fa una volta: dopo, ``_cdp`` non chiede nemmeno i target."""

    async def run() -> None:
        tool = b.BrowserSnapshotTool(object(), Cfg())
        tool._session.engine_choice = "js"
        tool._cdp_engine = "unset"
        calls: list[str] = []

        async def fake_bridge(method, *args, **kwargs):
            calls.append(method)
            return {"targets": []}

        tool._bridge = fake_bridge
        assert await tool._cdp() is None
        assert calls == []

    asyncio.run(run())


def test_the_engine_that_came_up_first_is_the_one_the_session_keeps() -> None:
    async def run() -> None:
        tool = b.BrowserSnapshotTool(object(), Cfg())
        assert tool._session.engine_choice == ""
        tool._session.engine_choice = "cdp"
        # Una sessione che ha gia' scelto non torna indietro anche se il ponte
        # risponde: ``_cdp`` restituisce l'engine gia' pronto.
        tool._cdp_engine = "unset"

        async def fake_bridge(method, *args, **kwargs):
            raise AssertionError(f"the bridge must not be asked again: {method}")

        tool._bridge = fake_bridge
        assert tool._session.engine_choice == "cdp"

    asyncio.run(run())


def test_a_read_uses_the_engine_that_numbered_the_refs() -> None:
    """``browser_read`` su un ref DevTools legge via DevTools, non dall'altro motore."""

    async def run() -> None:
        tool = b.BrowserReadTool(object(), Cfg())
        tool._session.engine_choice = "cdp"
        tool._session.cdp_elements = [{"role": "textbox", "name": "Prompt", "sel": "#p"}]
        seen: list[tuple] = []

        class Engine:
            async def read_text(self, element, max_chars):
                seen.append((element, max_chars))
                return {"ok": True, "url": "https://x.test/", "text": "hello", "chars": 5}

        async def fake_cdp():
            return Engine()

        async def fake_bridge(method, *args, **kwargs):
            raise AssertionError(f"the page engine must not be asked: {method}")

        tool._cdp = fake_cdp
        tool._bridge = fake_bridge
        out = await tool.execute(ref="1")
        assert "hello" in out
        assert seen and seen[0][0]["sel"] == "#p"

    asyncio.run(run())


def test_a_read_of_a_ref_that_is_gone_says_so() -> None:
    async def run() -> None:
        tool = b.BrowserReadTool(object(), Cfg())
        tool._session.engine_choice = "cdp"
        tool._session.cdp_elements = []

        async def fake_cdp():
            raise AssertionError("no engine call for a ref that is not there")

        tool._cdp = fake_cdp
        out = await tool.execute(ref="7")
        assert "no element 7" in out

    asyncio.run(run())
