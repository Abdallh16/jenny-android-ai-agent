"""`browser_do` sulla strada CDP: ref numerici, tocco vero, e l'overlay detto.

La fotografia presa via CDP numera gli elementi; `browser_do` tocca quelli, e
quando qualcosa li copre lo dice invece di rispondere «ok».
"""

from __future__ import annotations

from types import SimpleNamespace

from jenny.agent.tools.browser import BrowserDoTool, _render_cdp_snapshot


class FakeEngine:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.clicked: list[dict] = []
        self.typed: list[tuple[dict, str]] = []

    async def click(self, element):
        self.clicked.append(element)
        if self.fail:
            return {"ok": False, "error": "something else is on top of it (menu \"Menu\")"}
        return {"ok": True, "closed": ""}

    async def type_text(self, element, text):
        self.typed.append((element, text))
        return {"ok": True}

    async def select(self, element, value):
        return {"ok": True, "selected": value}

    async def press(self, key, code):
        return {"ok": True}

    async def scroll(self, screens, direction="down"):
        return {"ok": True}

    async def snapshot(self, max_chars=2000):
        return {
            "url": "https://aistudio.google.com/", "title": "AI Studio",
            "elements": [{"role": "button", "name": "Run", "box": [1, 2, 30, 30]}],
            "text": "page",
        }


def _tool(elements: list[dict]) -> SimpleNamespace:
    return SimpleNamespace(
        _session=SimpleNamespace(
            cdp_elements=elements,
            cdp_uids={str(e["uid"]): e for e in elements if e.get("uid")},
            last_index={},
        ),
        max_snapshot_chars=2000,
        _cdp_element=lambda ref: next(
            (e for e in elements if str(e.get("uid") or "") == str(ref).strip()), None,
        ),
    )


ELEMENTS = [
    {"uid": "1_3", "role": "button", "name": "Output settings", "box": [10, 10, 100, 40]},
    {"uid": "1_4", "role": "textbox", "name": "Prompt", "box": [0, 0, 300, 80]},
]


def test_the_snapshot_numbers_the_elements_and_remembers_them() -> None:
    session = SimpleNamespace(last_index={})
    text = _render_cdp_snapshot(
        {"url": "u", "title": "t", "elements": ELEMENTS, "text": "hello"}, session,
    )
    assert 'uid=1_3 button "Output settings"' in text
    assert 'uid=1_4 textbox "Prompt"' in text
    assert session.last_index["1_3"] == ("button", "Output settings")


async def test_a_click_goes_through_the_engine_by_number() -> None:
    engine = FakeEngine()
    tool = _tool(ELEMENTS)
    out = await BrowserDoTool._cdp_steps(tool, engine, [{"action": "click", "ref": "1_3"}])
    assert "1. click: ok" in out
    assert engine.clicked[0]["name"] == "Output settings"


async def test_a_covered_element_is_reported_not_retried() -> None:
    engine = FakeEngine(fail=True)
    tool = _tool(ELEMENTS)
    out = await BrowserDoTool._cdp_steps(tool, engine, [{"action": "click", "ref": "1_3"}])
    assert out.startswith("Error: click failed")
    assert "on top of it" in out
    assert len(engine.clicked) == 1  # una volta sola: niente ritentativi


async def test_typing_touches_the_field_then_inserts() -> None:
    engine = FakeEngine()
    tool = _tool(ELEMENTS)
    out = await BrowserDoTool._cdp_steps(
        tool, engine, [{"action": "type", "ref": "1_4", "text": "hello"}],
    )
    assert "1. type: ok" in out
    assert engine.typed[0][1] == "hello"


async def test_a_ref_that_is_gone_says_so() -> None:
    engine = FakeEngine()
    tool = _tool(ELEMENTS)
    out = await BrowserDoTool._cdp_steps(tool, engine, [{"action": "click", "ref": "1_99"}])
    assert "no element 1_99" in out


async def test_every_action_runs_on_the_same_engine_as_the_refs() -> None:
    """Round kira17.3: un motore solo. Nessun passo passa all'altro motore."""
    engine = FakeEngine()
    tool = _tool(ELEMENTS)
    for step, expected in (
        ({"action": "select", "ref": "1_3", "value": "x"}, "select: ok"),
        ({"action": "press", "key": "Enter"}, "press: ok"),
        ({"action": "scroll", "amount": 2}, "scroll: ok"),
        ({"action": "wait", "ms": 1}, "wait: ok"),
    ):
        out = await BrowserDoTool._cdp_steps(tool, engine, [step])
        assert out is not None and expected in out


async def test_an_action_nobody_knows_is_refused_not_handed_to_another_engine() -> None:
    engine = FakeEngine()
    tool = _tool(ELEMENTS)
    out = await BrowserDoTool._cdp_steps(tool, engine, [{"action": "hover", "ref": "1_3"}])
    assert out is None
