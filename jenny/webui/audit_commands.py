"""«النشاط»: cosa ha fatto Kira, in ordine, con l'ora e l'esito.

Legge il registro che ``jenny.runtime.audit`` scrive a ogni tool call. Di sola
lettura: un registro che l'agente puo' riscrivere non e' un testimone.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from jenny.webui.commands import CommandContext


async def audit_list(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.runtime import audit

    limit = int(params.get("limit") or 60)
    return {"ok": True, "entries": audit.recent(limit)}


AUDIT_COMMANDS = {"audit.list": audit_list}
