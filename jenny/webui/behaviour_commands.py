"""«سلوكها»: le righe che lui scrive su come deve comportarsi Kira.

Sono comandi e non route perche' scrivono (``tests/webui/test_http_write_routes_inventory.py``),
e perche' la schermata li chiama sullo stesso canale di tutto il resto.

Chi scrive e' **l'utente**: nessun tool dell'agente tocca ``BEHAVIOUR.md``. Una
riga che l'agente aggiunge a se stesso e' un'istruzione che nessuno ha dato.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from jenny.webui.commands import CommandContext, CommandError


async def behaviour_list(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Le voci, dalla piu' vecchia: la schermata le mostra nell'ordine in cui
    sono state scritte, ed e' l'ordine in cui entrano nel prompt."""
    from jenny.runtime import behaviour

    items = behaviour.entries()
    return {"ok": True, "entries": items, "count": len(items)}


async def behaviour_add(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.runtime import behaviour

    text = str(params.get("text") or "")
    added = behaviour.add(text)
    if added is None:
        raise CommandError("bad_request", "write something first")
    return {"ok": True, "entry": added, "entries": behaviour.entries()}


async def behaviour_undo(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.runtime import behaviour

    if not behaviour.undo_last():
        raise CommandError("bad_request", "there is nothing to undo")
    return {"ok": True, "entries": behaviour.entries()}


async def behaviour_clear(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.runtime import behaviour

    behaviour.clear()
    return {"ok": True, "entries": []}


BEHAVIOUR_COMMANDS = {
    "behaviour.list": behaviour_list,
    "behaviour.add": behaviour_add,
    "behaviour.undo": behaviour_undo,
    "behaviour.clear": behaviour_clear,
}
