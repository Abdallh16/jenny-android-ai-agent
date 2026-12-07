"""Lo stato del sonno: perche' Kira e' sveglia, e quando torna a dormire.

``gateway.status`` e' di sola lettura, e sta qui e non in una route perche' la
WebUI lo chiede sullo stesso canale di tutto il resto (``ws_rpc``).

Nasce dal difetto del 7/12/2026: il sonno per inattivita' c'era, ma sei reti di
sicurezza la riaccendevano, e dall'esterno — un telefono, nessun logcat — non
c'era modo di sapere *perche'* fosse sveglia. La riga che legge questo comando
dice il motivo dell'ultimo giro (``code``, traducibile) e la prossima scadenza.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from jenny.webui.commands import CommandContext


async def gateway_status(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Sveglia o dormiente, perche', e quando e' previsto il prossimo risveglio."""
    from jenny.runtime import kira_lifecycle
    from jenny.runtime.lifecycle import last_report

    report = last_report()
    state = await kira_lifecycle.state()
    next_due = int(state.get("nextDueMs") or 0)
    if next_due <= 0 and report is not None and report.next_due_ms:
        next_due = int(report.next_due_ms)
    return {
        "ok": True,
        "awake": not bool(state.get("asleep")),
        "keepAwake": bool(state.get("keepAwake")),
        "code": report.code if report is not None else "",
        "reason": report.reason if report is not None else "",
        "nextDueMs": next_due,
        "sleptAtMs": int(state.get("sleptAtMs") or 0),
        "sleepReason": str(state.get("sleepReason") or ""),
    }


async def gateway_keep_awake(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """L'interruttore «resta su per Telegram»: spento, torna a dormire da sola."""
    from jenny.runtime import kira_lifecycle

    saved = await kira_lifecycle.set_keep_awake(bool(params.get("enabled")))
    return {"ok": True, "keepAwake": saved}


GATEWAY_COMMANDS = {
    "gateway.status": gateway_status,
    "gateway.keepAwake": gateway_keep_awake,
}
