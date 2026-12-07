"""I comandi ``browser.*``: il browser di Kira, aperto dall'utente.

``browser.show`` apre la schermata con i tocchi accesi (accesso una volta, i
cookie restano); ``browser.signout`` dimentica gli accessi; ``browser.status``
dice se il browser c'e' o e' spento, e perche'. Sono comandi e non route perche'
aprono una schermata e scrivono (``tests/webui/test_http_write_routes_inventory.py``).

La sessione e' quella di Kira (``MAIN_OWNER``): stessa WebView, stesso profilo.
L'utente e l'agente non la guidano insieme: mentre guida l'utente gli strumenti
``browser_*`` rispondono che aspettano (v. ``JennyBrowserBridge.userDrivingBlock``).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from jenny.webui.commands import CommandContext, CommandError

_TIMEOUT_S = 15


def _android_context() -> Any:
    from jenny.runtime.context import get_android_context

    return get_android_context()


def _web_enabled() -> bool:
    from jenny.config.loader import load_config

    return bool(load_config().tools.android_web.enable)


async def _call(method: str, *args: Any) -> dict[str, Any]:
    from jenny.agent.tools import browser

    context = _android_context()
    if not context:
        raise CommandError("unavailable", "Kira's browser needs the Android app")
    if not _web_enabled():
        raise CommandError("unavailable", "web access is off")
    out = await browser._call(
        context, method, *args, timeout=_TIMEOUT_S, owner=browser.MAIN_OWNER,
    )
    if out.get("error"):
        raise CommandError("failed", str(out["error"])[:300])
    return out


async def browser_show(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Apre il browser di Kira per l'utente (``url`` facoltativo, http/https)."""
    url = str(params.get("url", "") or "").strip()
    if url and not url.startswith(("http://", "https://")):
        raise CommandError("bad_request", "only http and https addresses")
    await _call("showForUser", url)
    return {"ok": True}


async def browser_signout(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Dimentica gli accessi del browser di Kira (cookie e storage)."""
    await _call("clearSavedSignIns")
    return {"ok": True}


async def browser_status(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Se il browser di Kira esiste in questa esecuzione, e se no perche'.

    ``state``: ``ready`` · ``web_off`` (l'interruttore del web e' spento: i
    ``browser_*`` non si registrano finche' non lo si accende e si riavvia) ·
    ``no_android`` · ``no_bridge`` (la classe nativa non si carica) ·
    ``not_in_scope`` (modulo, bridge e interruttore a posto, ma il registro del
    turno non li ha: l'agente gira con uno scope che non li carica).
    """
    try:
        from jenny.agent.tools import browser
    except Exception as exc:  # modulo che sul telefono non si carica
        return {"ok": True, "state": "module_missing", "detail": str(exc)[:200]}
    if not _android_context():
        return {"ok": True, "state": "no_android", "detail": "no Android context in this process"}
    if not _web_enabled():
        return {"ok": True, "state": "web_off", "detail": "tools.androidWeb.enable is false"}
    try:
        browser._resolve_bridge_class()
    except Exception as exc:  # la classe nativa non si trova
        return {"ok": True, "state": "no_bridge", "detail": str(exc)[:200]}
    # E la domanda che mancava: il registro del turno ce li ha? La risposta e'
    # la stessa che il prompt riceve (`registry_state`), cosi' pannello e
    # prompt non possono raccontare due cose diverse.
    state = browser.registry_state()
    return {"ok": True, "state": state["state"], "detail": state["detail"]}


BROWSER_COMMANDS = {
    "browser.show": browser_show,
    "browser.signout": browser_signout,
    "browser.status": browser_status,
}
