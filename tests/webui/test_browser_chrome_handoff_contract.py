"""La via d'uscita per i siti che dentro una WebView non funzionano.

Google risponde «permesso negato» ad AI Studio e ai flussi di accesso quando la
pagina gira dentro la WebView di un'altra app, e non c'e' niente nella pagina
che possiamo cambiare (08/12/2026). Due cose oneste, e sono queste:

- **una maschera coerente**: lo User-Agent si costruisce dalla WebView vera del
  telefono (modello, Android, Chrome giusti) togliendo solo `wv` e
  `Version/x.y`, invece di dichiarare un altro telefono;
- **il Chrome del telefono come strada che funziona sempre**: `browser_open`
  con `chrome=true` passa l'indirizzo a Chrome con un `ACTION_VIEW`, e lo dice
  all'utente invece di fingere che la pagina abbia funzionato dentro Kira.
"""

from __future__ import annotations

from support.kotlin_source import function_body, read_source

WEBVIEW = read_source("HiddenWebView")
BRIDGE = read_source("JennyBrowserBridge")


def test_the_user_agent_comes_from_the_phone() -> None:
    body = function_body(WEBVIEW, "userAgent")
    assert "WebSettings.getDefaultUserAgent" in body, "niente telefoni inventati"
    assert 'replace("; wv", "")' in body, "il token che dichiara la WebView"
    assert "Version/" in body


def test_the_webview_uses_it() -> None:
    assert "settings.userAgentString = userAgent(context)" in function_body(WEBVIEW, "create")


def test_pages_get_their_permissions() -> None:
    """Senza `onPermissionRequest` la WebView rifiuta tutto in silenzio."""
    body = function_body(WEBVIEW, "create")
    assert "onPermissionRequest" in body
    assert "request?.grant(request.resources)" in body


def test_chrome_is_a_real_handoff() -> None:
    body = function_body(BRIDGE, "openInChrome")
    assert "Intent.ACTION_VIEW" in body
    assert "com.android.chrome" in body, "Chrome se c'e'"
    assert "FLAG_ACTIVITY_NEW_TASK" in body


def test_the_tool_can_ask_for_it() -> None:
    """Il parametro esiste, e il ramo che lo usa passa l'indirizzo al ponte."""
    from jenny.agent.tools.browser import BrowserOpenTool

    schema = str(getattr(BrowserOpenTool, "_parameters", "") or getattr(
        BrowserOpenTool, "parameters", ""))
    assert "chrome" in schema or "chrome" in BrowserOpenTool.execute.__code__.co_varnames, (
        "il modello deve poterlo chiedere"
    )
    consts = BrowserOpenTool.execute.__code__.co_consts
    assert any(isinstance(c, str) and "openInChrome" in c for c in consts)


def test_the_code_fallback_does_not_need_the_page_button() -> None:
    """`navigator.clipboard` fallisce in una WebView senza fuoco: il testo si
    legge dalla pagina e si mette negli appunti dal lato Android."""
    body = function_body(BRIDGE, "copyCodeFromPage")
    assert "ClipboardManager" in body
    assert "setPrimaryClip" in body
    assert "querySelectorAll('pre, code" in body, "il blocco che l'utente guarda"


def test_the_tool_is_there_and_says_what_it_copied() -> None:
    from jenny.agent.tools.browser import BrowserCopyCodeTool

    assert BrowserCopyCodeTool.name == "browser_copy_code"
    consts = BrowserCopyCodeTool.execute.__code__.co_consts
    assert any(isinstance(c, str) and "copyCodeFromPage" in c for c in consts)
