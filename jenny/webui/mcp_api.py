"""Helper REST per i server MCP dalla WebUI.

Stesso confine di ``telegram_api``: qui vivono la forma del payload e le
mutazioni di config consentite (aggiungi, rimuovi, autorizza). I token OAuth
non passano di qui e non tornano mai al client: stanno nel Keystore Android,
``config.json`` tiene solo nome e URL.

Lo stato che la schermata mostra viene da ``jenny.mcp.state``, cioe' dall'ultimo
giro di scoperta vero. Quando non c'e' — appena avviata, o server mai provato —
la voce dice ``unknown`` e la schermata scrive "mai controllato" invece di
inventare un pallino verde.
"""

from __future__ import annotations

import re
from typing import Any

from jenny.config.loader import load_config
from jenny.config.store import mutate
from jenny.mcp import state as mcp_state
from jenny.mcp.client import McpClient
from jenny.mcp.tools import native

NAME_RE = re.compile(r"[a-zA-Z0-9_-]{1,40}")


class McpError(ValueError):
    """Un rifiuto leggibile: il chiamante lo mostra, non lo registra come guasto."""


def mcp_status_payload(config: Any = None) -> dict[str, Any]:
    """I server configurati, con lo stato dell'ultimo controllo."""
    cfg = config if config is not None else load_config()
    known = mcp_state.snapshot()
    servers: list[dict[str, Any]] = []
    for name, server in (cfg.tools.mcp or {}).items():
        entry = known.get(name, {})
        enabled = bool(server.get("enabled", True))
        if not enabled:
            status = "disabled"
        else:
            status = str(entry.get("status") or "unknown")
        servers.append(
            {
                "name": name,
                "url": str(server.get("url", "")),
                "enabled": enabled,
                "transport": "HTTPS",
                "status": status,
                "detail": str(entry.get("detail", "")),
                "tools": int(entry.get("tools", 0)),
                "checkedAt": float(entry.get("checked_at", 0) or 0),
            }
        )
    servers.sort(key=lambda item: item["name"].lower())
    return {"servers": servers, "authorizeAvailable": native() is not None}


async def add_mcp_server(server: str, url: str) -> dict[str, Any]:
    """Aggiunge un server dopo aver verificato l'URL come fa il tool ``mcp``."""
    name = (server or "").strip()
    target = (url or "").strip()
    if not NAME_RE.fullmatch(name):
        raise McpError("server must be 1-40 letters, digits, underscores or hyphens")
    if not target:
        raise McpError("url is required")
    check = McpClient(target)
    try:
        await check._validate(target)
    except ValueError as exc:
        raise McpError(str(exc)) from exc
    finally:
        await check.close()
    await mutate(lambda cfg: cfg.tools.mcp.update({name: {"url": target, "enabled": True}}))
    mcp_state.forget(name)
    return mcp_status_payload()


async def remove_mcp_server(server: str) -> dict[str, Any]:
    name = (server or "").strip()
    if not name:
        raise McpError("server is required")
    await mutate(lambda cfg: cfg.tools.mcp.pop(name, None))
    bridge = native()
    if bridge is not None:
        try:
            await bridge.remove(name)
        except Exception:  # noqa: BLE001 - la config e' gia' cambiata
            pass
    mcp_state.forget(name)
    return mcp_status_payload()


async def authorize_mcp_server(server: str, client_id: str = "") -> str:
    """Apre il sign-in OAuth nel Custom Tab. Solo sull'app Android."""
    name = (server or "").strip()
    cfg = load_config().tools.mcp.get(name)
    if not cfg:
        raise McpError("add this server first")
    bridge = native()
    if bridge is None:
        raise McpError("sign-in requires the Android app")
    import asyncio

    return str(await asyncio.to_thread(bridge.authorize, name, str(cfg["url"]), client_id))
