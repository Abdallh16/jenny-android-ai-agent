"""Il browser di Kira, aperto dall'utente (68655474).

Tre difetti, un solo filo: lei diceva di non averlo, lui non aveva dove
accedere, e il sign-in MCP raccontava «aperto» senza che nessuno lo sapesse.
Qui si tiene fermo quel che si puo' tenere senza telefono.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from jenny.agent.tools import browser
from jenny.webui import browser_commands, mcp_commands
from jenny.webui.commands import CommandError


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


# ── browser.status dice il perche', non solo «no» ───────────────────────────


@pytest.fixture(autouse=True)
def _tools_loaded(monkeypatch):
    """Il registro dell'ultimo turno ha i ``browser_*``: e' il caso normale.

    Da quando lo stato guarda anche il registro vivo (`registry_state`), senza
    questa riga ogni test dipenderebbe da quale altro test ha caricato i tool
    prima — cioe' dall'ordine, che e' il modo peggiore di avere un banco verde.
    """
    from jenny.agent.tools import loader as tool_loader

    monkeypatch.setattr(
        tool_loader, "last_load", lambda: ("core", frozenset({"browser_open"})),
    )


@pytest.mark.parametrize(
    ("android", "web", "expected"),
    [(None, True, "no_android"), (object(), False, "web_off"), (object(), True, "ready")],
)
def test_status_names_the_reason(monkeypatch, android, web, expected) -> None:
    monkeypatch.setattr(browser_commands, "_android_context", lambda: android)
    monkeypatch.setattr(browser_commands, "_web_enabled", lambda: web)
    monkeypatch.setattr(browser, "_resolve_bridge_class", lambda: object)
    out = _run(browser_commands.browser_status(None, {}))
    assert out["state"] == expected


@pytest.mark.parametrize(
    ("android", "web", "expected_detail"),
    [
        (None, True, "no Android context"),
        (object(), False, "tools.androidWeb.enable is false"),
    ],
)
def test_status_carries_a_detail_line_for_every_state(
    monkeypatch, android, web, expected_detail,
) -> None:
    """Il pannello stampa il perche' accanto allo stato: senza, una riga "no" e'
    indistinguibile da un difetto diverso (7/12/2026)."""
    monkeypatch.setattr(browser_commands, "_android_context", lambda: android)
    monkeypatch.setattr(browser_commands, "_web_enabled", lambda: web)
    out = _run(browser_commands.browser_status(None, {}))
    assert expected_detail in out["detail"]


def test_the_gate_state_agrees_with_the_panel(monkeypatch) -> None:
    """La stessa verita' per il prompt e per il pannello: una sola funzione."""
    monkeypatch.setattr(browser, "_resolve_bridge_class", lambda: object)
    monkeypatch.setattr(
        "jenny.runtime.context.get_android_context", lambda: None,
    )
    assert browser.gate_state()["state"] == "no_android"


def test_status_says_when_the_native_bridge_does_not_load(monkeypatch) -> None:
    def boom():
        raise RuntimeError("no bridge")

    monkeypatch.setattr(browser_commands, "_android_context", lambda: object())
    monkeypatch.setattr(browser_commands, "_web_enabled", lambda: True)
    monkeypatch.setattr(browser, "_resolve_bridge_class", boom)
    assert _run(browser_commands.browser_status(None, {}))["state"] == "no_bridge"


def test_ready_still_says_when_the_turn_has_no_browser_tools(monkeypatch) -> None:
    """Il gate aperto non basta: se il turno non ha caricato i browser_*, il
    pannello lo dice invece di un «pronto» che manda fuori strada."""
    from jenny.agent.tools import loader as tool_loader

    monkeypatch.setattr(browser_commands, "_android_context", lambda: object())
    monkeypatch.setattr(browser_commands, "_web_enabled", lambda: True)
    monkeypatch.setattr(browser, "_resolve_bridge_class", lambda: object)
    monkeypatch.setattr(
        tool_loader, "last_load",
        lambda: ("orchestrator", frozenset({"chrome_open", "phone_do", "message"})),
    )
    out = _run(browser_commands.browser_status(None, {}))
    assert out["state"] == "not_in_scope"
    assert "without browser_*" in out["detail"]
    assert "orchestrator" in out["detail"], "lo scope e' la causa: va nominato"


def test_show_refuses_anything_but_http(monkeypatch) -> None:
    with pytest.raises(CommandError):
        _run(browser_commands.browser_show(None, {"url": "file:///etc/passwd"}))
    with pytest.raises(CommandError):
        _run(browser_commands.browser_show(None, {"url": "javascript:alert(1)"}))


def test_show_is_a_clear_failure_when_web_is_off(monkeypatch) -> None:
    monkeypatch.setattr(browser_commands, "_android_context", lambda: object())
    monkeypatch.setattr(browser_commands, "_web_enabled", lambda: False)
    with pytest.raises(CommandError):
        _run(browser_commands.browser_show(None, {}))


def test_show_calls_the_main_owner_session(monkeypatch) -> None:
    seen = {}

    async def fake_call(context, method, *args, **kwargs):
        seen.update(method=method, args=args, owner=kwargs.get("owner"))
        return {"ok": True}

    monkeypatch.setattr(browser_commands, "_android_context", lambda: object())
    monkeypatch.setattr(browser_commands, "_web_enabled", lambda: True)
    monkeypatch.setattr(browser, "_call", fake_call)
    _run(browser_commands.browser_show(None, {"url": "https://example.com"}))
    assert seen == {"method": "showForUser", "args": ("https://example.com",), "owner": "main"}


def test_the_commands_are_registered() -> None:
    from jenny.webui.commands import _COMMAND_FAMILIES

    assert _COMMAND_FAMILIES["browser"] == (
        "jenny.webui.browser_commands", "BROWSER_COMMANDS",
    )
    assert set(browser_commands.BROWSER_COMMANDS) == {
        "browser.show", "browser.signout", "browser.status",
    }


# ── il profilo del browser di Kira resta; quello degli aiutanti no ───────────


class _Bridge:
    calls: list[tuple]

    def __init__(self, *args):
        type(self).calls.append(args)


def test_the_main_owner_asks_for_a_persistent_profile() -> None:
    _Bridge.calls = []
    browser._construct_bridge(_Bridge, "ctx", 0, persistent=True)
    assert _Bridge.calls == [("ctx", 0, True)]


def test_a_helper_stays_incognito() -> None:
    _Bridge.calls = []
    browser._construct_bridge(_Bridge, "ctx", 1)
    assert _Bridge.calls == [("ctx", 1)]


def test_an_old_apk_without_the_third_argument_still_opens() -> None:
    class Old:
        def __init__(self, context, slot=0):
            self.args = (context, slot)

    made = browser._construct_bridge(Old, "ctx", 2, persistent=True)
    assert made.args == ("ctx", 2)


def test_the_idle_watcher_leaves_an_open_screen_alone() -> None:
    session = browser._Session("main")
    assert browser._user_screen_open(session) is False
    session.instance = SimpleNamespace(isScreenOpen=lambda: True)
    assert browser._user_screen_open(session) is True
    session.instance = SimpleNamespace(isScreenOpen=lambda: (_ for _ in ()).throw(RuntimeError()))
    assert browser._user_screen_open(session) is False


# ── il sign-in MCP non dice mai «aperto» ─────────────────────────────────────


def test_mcp_authorize_hands_the_link_to_the_user(monkeypatch) -> None:
    from jenny.webui import mcp_api

    async def fake(server, client_id=""):
        return "WAITING FOR THE USER: x needs them to sign in:\nhttps://auth.example/authorize?a=1&b=2\nStop here."

    monkeypatch.setattr(mcp_api, "authorize_mcp_server", fake)
    out = _run(mcp_commands.mcp_authorize(None, {"server": "notion"}))
    assert out["link"] == "https://auth.example/authorize?a=1&b=2"
    assert "opened" not in str(out).lower()


def test_mcp_authorize_without_a_link_says_why(monkeypatch) -> None:
    from jenny.webui import mcp_api

    async def fake(server, client_id=""):
        return "This server did not publish OAuth details, so it cannot be signed into automatically."

    monkeypatch.setattr(mcp_api, "authorize_mcp_server", fake)
    out = _run(mcp_commands.mcp_authorize(None, {"server": "notion"}))
    assert out["link"] == ""
    assert "did not publish" in out["reason"]


def test_the_authorize_tool_never_claims_it_opened_anything() -> None:
    from jenny.mcp.tools import McpAuthorize

    text = McpAuthorize.description.lower()
    assert "link" in text and "do not say you opened it" in text


def test_the_kotlin_sign_in_never_returns_opened() -> None:
    from tests.support.kotlin_source import read_source

    src = read_source("android/app/src/main/java/com/flagdizero/jenny/McpOAuth.kt")
    start = src[src.index("fun start("): src.index("fun complete(")]
    assert "Opened the sign-in page" not in start
    assert "WAITING FOR THE USER" in start and "$authUrl" in start


# ── il prompt dice quali browser ha davvero ──────────────────────────────────


def _contract(has_names: set[str]) -> str:
    from jenny.utils.prompt_templates import render_template

    return render_template(
        "agent/tool_contract.md",
        orchestrator=False,
        has=lambda name: name in has_names,
        output_path="/out",
        project=False,
    )


def test_the_prompt_lists_the_browser_tools_she_has() -> None:
    text = _contract({"browser_open", "browser_snapshot", "chrome_open", "web_fetch"})
    assert "`browser_open` `browser_snapshot`" in text
    assert "`chrome_*`" in text
    assert "switched off" not in text


def test_the_prompt_says_plainly_when_the_in_app_browser_is_off() -> None:
    text = _contract({"chrome_open", "chrome_snapshot"})
    assert "It is not available in this run" in text
    assert "an in-app browser" in text


def test_the_prompt_names_the_real_state_not_the_switch() -> None:
    """Con i browser_* assenti il prompt dice lo stato vero (7/12/2026: diceva
    «l'impostazione e' chiusa» mentre l'interruttore era acceso)."""
    from jenny.utils.prompt_templates import render_template

    # Gli stati sono quelli che il gate emette davvero (08/12/2026): la lista
    # nominava `module_missing`, che nessun percorso produce, e taceva `ready`,
    # `unknown` e `no_android` — cioè proprio lo stato in cui il gate non riesce
    # a leggere niente. Un test che li insegue deve partire dalla stessa lista.
    for state, fragment in (
        ("ready", "the browser tools are in this run"),
        ("no_bridge", "the phone's WebView failed to load"),
        ("no_android", "the app is running without Android"),
        ("web_off", "the switch is off"),
        ("not_in_scope", "started without them"),
        ("unknown", "the gate could not be read at all"),
    ):
        text = render_template(
            "agent/tool_contract.md",
            orchestrator=True,
            has=lambda name: name in {"chrome_open", "chrome_snapshot"},
            browser_state={"state": state, "detail": "because"},
            output_path="/out",
            project=False,
        )
        assert f"state `{state}`" in text
        assert fragment in text
        assert "usually because web access is off" not in text
        assert "module_missing" not in text


def test_the_prompt_tells_her_a_missing_result_is_a_failure() -> None:
    text = _contract({"chrome_open"})
    assert "no result, a refusal or an error is a" in text.lower().replace("\n", " ")
    assert "never fill in a missing result" in text.lower()


def test_a_browser_failure_is_never_a_reason_to_switch_to_chrome() -> None:
    """7/12/2026: il contratto diceva che un errore dei `browser_*` «e' una
    ragione» per passare ai `chrome_*`, e lei offriva Chrome quando un click
    falliva. Il browser di Kira e' la superficie: un errore si dice, con la sua
    ragione, e si riprova dentro la stessa sessione."""
    # `web_fetch` c'e' perche' la sezione dei due browser vive dentro il blocco
    # del web: senza, il contratto non la rende affatto.
    text = _contract({"browser_open", "browser_snapshot", "chrome_open", "web_fetch"})
    flat = " ".join(text.split())
    assert "A `chrome_*` or `browser_*` error that says so is a reason" not in flat
    assert "A failure inside Kira's browser is never a reason to switch" in flat
    assert "never offer it because a `browser_*` step failed" in flat
