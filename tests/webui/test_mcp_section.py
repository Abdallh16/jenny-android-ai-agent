"""La sezione MCP: la pagina esiste, ed e' agganciata a qualcosa di vero.

L'utente non trovava nessuna schermata che dicesse quali server MCP sono
collegati (68044151). Questo test non prova il disegno — quello lo fa
``node`` — ma le tre cose che, se mancassero, la pagina sarebbe di nuovo
invisibile o muta:

* la sezione e' registrata nel cassetto delle impostazioni;
* le stringhe ci sono in tutte e tre le lingue, con gli stati compresi;
* il client sa chiamare le quattro route che il backend espone.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "jenny" / "templates" / "ui" / "assets"
SETTINGS_JS = ASSETS / "mobile-settings.js"
API_JS = ASSETS / "shared" / "api-client.js"

STATUS_KEYS = ("ready", "disabled", "unknown", "needs_sign_in", "error")


def test_the_section_is_registered_in_the_settings_drawer() -> None:
    source = SETTINGS_JS.read_text()
    assert "mcp: () => this._group('mcp'" in source
    assert "this._loadMcp();" in source
    assert "async _loadMcp()" in source


def test_reads_by_route_and_writes_by_command() -> None:
    """Lo stato si legge da una route, le scritture sono comandi del WebSocket."""
    assert "/api/settings/mcp'" in API_JS.read_text()
    rpc_source = (ASSETS / "shared" / "rpc-client.js").read_text()
    assert "mcp(method, params = {})" in rpc_source
    settings = SETTINGS_JS.read_text()
    for method in ("add", "remove", "authorize"):
        assert f"rpc.mcp('{method}'" in settings, method
    assert "api.addMcpServer" not in settings
    assert "api.removeMcpServer" not in settings


def test_every_locale_has_the_strings_and_every_status() -> None:
    for locale in ("en", "it", "ar"):
        data = json.loads((ASSETS / "i18n" / f"{locale}.json").read_text())
        block = data["settings"]["mcp"]
        for key in ("title", "empty", "add", "refresh", "remove", "signIn", "tools",
                    "hint", "loadFailed", "addFailed", "removeFailed"):
            assert block.get(key), (locale, key)
        for status in STATUS_KEYS:
            assert block["status"].get(status), (locale, status)


def test_an_unknown_status_is_shown_as_it_is_not_invented() -> None:
    """Il server che non e' mai stato provato non deve diventare "collegato"."""
    source = SETTINGS_JS.read_text()
    assert "settings.mcp.status.${server.status}" in source
    assert "return server.status;" in source
