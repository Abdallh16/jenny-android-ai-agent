"""Lo snapshot e' quello di Google: un albero con gli uid, non una lista.

Il contratto, preso da ``chrome-devtools-mcp``: la fotografia e' testo, ogni
elemento porta un ``uid`` suo (``1_7``) e l'indentazione dice chi sta dentro
chi; i passi ricevono l'uid, non la posizione nella lista. Cosi' due fotografie
di seguito non cambiano i numeri sotto il modello, e un elemento sparito si
riconosce invece di puntare a un altro.
"""

from __future__ import annotations

from types import SimpleNamespace

from jenny.agent.tools import browser as b
from jenny.agent.tools.browser import BrowserSnapshotTool, _render_cdp_snapshot


class Cfg:
    timeout = 5
    max_snapshot_chars = 100
    max_read_chars = 100
    idle_close_s = 60
    max_sessions = 1
    engine = "v2"


def _shot() -> dict:
    return {
        "url": "https://aistudio.google.com/",
        "title": "AI Studio",
        "elements": [
            {"uid": "1_2", "depth": 0, "role": "heading", "name": "Welcome",
             "box": [0, 0, 300, 20]},
            {"uid": "1_5", "depth": 1, "role": "textbox", "name": "Prompt",
             "box": [0, 40, 300, 80]},
            {"uid": "1_6", "depth": 1, "role": "button", "name": "Run",
             "box": [0, 130, 80, 40]},
        ],
        "text": "hello",
    }


def test_the_snapshot_is_a_tree_of_uids() -> None:
    session = SimpleNamespace(last_index={})
    text = _render_cdp_snapshot(_shot(), session)
    assert 'uid=1_2 heading "Welcome"' in text
    assert '  uid=1_5 textbox "Prompt"' in text, "a child is indented under its region"
    assert session.cdp_uids["1_6"]["name"] == "Run"
    assert session.last_index["1_6"] == ("button", "Run")
    assert "ref is the uid above" in text


def test_the_uid_belongs_to_the_element_not_to_its_line() -> None:
    """Un elemento che resta in pagina tiene il suo uid anche se cambia posto."""
    session = SimpleNamespace(last_index={})
    _render_cdp_snapshot(_shot(), session)
    moved = _shot()
    moved["elements"] = moved["elements"][1:]  # l'intestazione non c'e' piu'
    text = _render_cdp_snapshot(moved, session)
    assert 'uid=1_5 textbox "Prompt"' in text
    assert session.cdp_uids["1_5"]["name"] == "Prompt"


def test_a_step_resolves_the_uid_to_the_element() -> None:
    tool = BrowserSnapshotTool(object(), Cfg())
    tool._session.cdp_uids = {"1_6": {"uid": "1_6", "role": "button", "name": "Run"}}
    assert tool._cdp_element("1_6")["name"] == "Run"
    assert tool._cdp_element("1_99") is None
    assert tool._cdp_element("not-a-uid") is None


def test_the_snapshot_script_numbers_the_elements_once() -> None:
    """La pagina assegna l'uid la prima volta e poi lo riusa: non e' un contatore
    che riparte a ogni fotografia (sarebbe di nuovo la posizione nella lista)."""
    from jenny.agent.tools.browser_cdp import _SNAPSHOT_JS

    assert "__kiraUids" in _SNAPSHOT_JS
    assert "new WeakMap()" in _SNAPSHOT_JS
    assert "depth" in _SNAPSHOT_JS
