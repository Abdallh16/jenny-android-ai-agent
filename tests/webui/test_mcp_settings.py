"""La schermata MCP: cosa mostra e cosa non inventa.

L'utente non trovava nessuna pagina che dicesse quali server MCP sono
collegati (68044151). Il payload e' quello che quella pagina legge, e le due
cose che non deve sbagliare sono:

* un server configurato compare **sempre**, anche se non e' mai stato provato —
  con stato ``unknown``, non con un verde finto;
* un server spento si dice spento, e non eredita lo stato dell'ultimo giro.

Lo stato arriva da ``jenny.mcp.state``, che lo tiene in memoria: dopo un riavvio
non si sa piu' niente ed e' giusto che la pagina lo dica.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from jenny.mcp import state as mcp_state
from jenny.webui import mcp_api


@pytest.fixture(autouse=True)
def _clean_state():
    mcp_state._STATE.clear()
    yield
    mcp_state._STATE.clear()


def _config(servers: dict) -> SimpleNamespace:
    return SimpleNamespace(tools=SimpleNamespace(mcp=servers))


def test_a_server_never_checked_is_unknown_not_green() -> None:
    config = _config({"notion": {"url": "https://mcp.notion.example", "enabled": True}})
    payload = mcp_api.mcp_status_payload(config)
    (server,) = payload["servers"]
    assert server["name"] == "notion"
    assert server["status"] == "unknown"
    assert server["tools"] == 0
    assert server["checkedAt"] == 0


def test_a_checked_server_carries_its_tool_count_and_status() -> None:
    mcp_state.record("notion", mcp_state.READY, tools=7)
    mcp_state.record("canva", mcp_state.NEEDS_SIGN_IN, detail="AuthRequiredError")
    config = _config(
        {
            "notion": {"url": "https://mcp.notion.example", "enabled": True},
            "canva": {"url": "https://mcp.canva.example", "enabled": True},
        }
    )
    payload = mcp_api.mcp_status_payload(config)
    by_name = {item["name"]: item for item in payload["servers"]}
    assert by_name["notion"]["status"] == mcp_state.READY
    assert by_name["notion"]["tools"] == 7
    assert by_name["notion"]["checkedAt"] > 0
    assert by_name["canva"]["status"] == mcp_state.NEEDS_SIGN_IN


def test_a_disabled_server_says_disabled_even_if_it_was_ready() -> None:
    mcp_state.record("notion", mcp_state.READY, tools=7)
    config = _config({"notion": {"url": "https://mcp.notion.example", "enabled": False}})
    (server,) = mcp_api.mcp_status_payload(config)["servers"]
    assert server["status"] == "disabled"
    assert server["enabled"] is False


def test_servers_come_back_in_a_stable_order() -> None:
    config = _config(
        {
            "zeta": {"url": "https://z.example", "enabled": True},
            "alpha": {"url": "https://a.example", "enabled": True},
        }
    )
    names = [item["name"] for item in mcp_api.mcp_status_payload(config)["servers"]]
    assert names == ["alpha", "zeta"]


def test_adding_a_bad_name_is_refused_before_touching_the_config() -> None:
    with pytest.raises(mcp_api.McpError):
        import asyncio

        asyncio.run(mcp_api.add_mcp_server("not a name", "https://example.com"))
