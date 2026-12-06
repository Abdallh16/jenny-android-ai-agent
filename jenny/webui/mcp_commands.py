"""I comandi ``mcp.*``: aggiungere, togliere, autorizzare un server MCP.

Scritture, quindi comandi del WebSocket e non route ``/api/`` (``CONTRIBUTING.md``,
e ``tests/webui/test_http_write_routes_inventory.py`` lo tiene fermo). La lettura
dello stato resta una route: non scrive niente.

Le regole sono quelle del tool ``mcp`` — nome di 1-40 caratteri, URL https
validato prima di scrivere, token solo nel Keystore — e vivono in
``jenny/webui/mcp_api.py``, che il tool e questa porta condividono.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from jenny.webui.commands import CommandContext, CommandError


async def _run(coro_factory) -> dict[str, Any]:
    from jenny.webui.mcp_api import McpError

    try:
        payload = await coro_factory()
    except McpError as exc:
        raise CommandError("bad_request", str(exc)) from exc
    if isinstance(payload, dict):
        return {"ok": True, "mcp": payload}
    return {"ok": True, "result": payload}


async def mcp_add(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Aggiunge un server (``server``, ``url``) e torna lo stato aggiornato."""
    from jenny.webui.mcp_api import add_mcp_server

    server = str(params.get("server", ""))
    url = str(params.get("url", ""))
    return await _run(lambda: add_mcp_server(server, url))


async def mcp_remove(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Toglie un server (``server``) e torna lo stato aggiornato."""
    from jenny.webui.mcp_api import remove_mcp_server

    return await _run(lambda: remove_mcp_server(str(params.get("server", ""))))


async def mcp_authorize(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Apre il sign-in OAuth del server (``server``) nel Custom Tab."""
    from jenny.webui.mcp_api import authorize_mcp_server

    server = str(params.get("server", ""))
    client_id = str(params.get("clientId", ""))
    out = await _run(lambda: authorize_mcp_server(server, client_id))
    # Mai «aperta»: se c'e' un link lo si da' all'utente da toccare; se non c'e',
    # il testo e' la spiegazione del perche' non si puo' (server senza OAuth...).
    text = str(out.get("result", ""))
    match = re.search(r"https://\S+", text)
    if match:
        return {"ok": True, "link": match.group(0).rstrip(".,)")}
    return {"ok": True, "link": "", "reason": text[:300]}


MCP_COMMANDS = {
    "mcp.add": mcp_add,
    "mcp.remove": mcp_remove,
    "mcp.authorize": mcp_authorize,
}
