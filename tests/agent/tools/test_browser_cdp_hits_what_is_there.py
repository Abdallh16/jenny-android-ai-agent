"""Il tocco controlla cosa c'e' **in quel punto**, e non ritenta alla cieca.

L'08/12/2026 a Kira e' comparsa una tendina sopra il pulsante delle impostazioni
in AI Studio e lei ha continuato a premere il pulsante che non c'era piu'. Qui la
regola: prima si guarda con ``elementFromPoint``, poi si tocca; se sopra c'e'
altro, si tocca quello (una tendina si chiude cosi') e si guarda di nuovo.
"""

from __future__ import annotations

import json

import pytest

from jenny.agent.tools.browser_cdp import CdpEngine


def _hit(name: str, role: str = "button", box=None) -> str:
    return json.dumps({
        "result": {"value": json.dumps({
            "tag": "div", "role": role, "name": name,
            "box": box or [10, 10, 100, 40],
        })},
    })


class Fake:
    def __init__(self, hits: list[str]) -> None:
        self.hits = list(hits)
        self.batches: list[list[dict]] = []

    async def call(self, method, params, timeout):
        expression = params.get("expression", "")
        if "elementFromPoint" in expression:
            return json.loads(self.hits.pop(0))
        return {"result": {"value": "true"}}

    async def batch(self, calls, timeout):
        self.batches.append(calls)
        return [{} for _ in calls]


def _engine(fake: Fake) -> CdpEngine:
    return CdpEngine(fake.call, fake.batch, timeout=5)


TARGET = {"role": "button", "name": "Output settings", "box": [10, 10, 100, 40]}


@pytest.mark.asyncio
async def test_a_clean_point_is_tapped_once() -> None:
    fake = Fake([_hit("Output settings")])
    result = await _engine(fake).click(TARGET)
    assert result["ok"] is True
    assert result["closed"] == ""
    assert len(fake.batches) == 1  # touchStart + touchEnd, un solo giro


@pytest.mark.asyncio
async def test_an_overlay_is_closed_first_and_then_the_target_is_tapped() -> None:
    fake = Fake([_hit("Menu", role="menu"), _hit("Output settings")])
    result = await _engine(fake).click(TARGET)
    assert result["ok"] is True
    assert "menu" in result["closed"]
    assert len(fake.batches) == 2  # il velo, poi il bersaglio


@pytest.mark.asyncio
async def test_an_overlay_that_will_not_go_says_what_is_on_top() -> None:
    fake = Fake([_hit("Menu", role="menu"), _hit("Menu", role="menu")])
    result = await _engine(fake).click(TARGET)
    assert result["ok"] is False
    assert "on top of it" in result["error"]
    assert "menu" in result["error"]
    # E ha provato a chiuderlo con Esc: due comandi di tasto, un giro.
    assert any(c[0]["method"] == "Input.dispatchKeyEvent" for c in fake.batches)


@pytest.mark.asyncio
async def test_the_tap_is_a_real_touch() -> None:
    fake = Fake([_hit("Output settings")])
    await _engine(fake).click(TARGET)
    kinds = [c["params"]["type"] for c in fake.batches[0]]
    assert kinds == ["touchStart", "touchEnd"]
