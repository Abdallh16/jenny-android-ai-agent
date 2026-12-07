"""La casa, e l'interruttore che le darebbe tutti i file del telefono.

``home.status`` legge; ``home.setAllFiles`` scrive, ed e' l'unica strada per
accendere il confine largo — dalla schermata, con l'avviso sotto gli occhi.
L'agente non puo' accenderlo da solo: non c'e' nessun tool che lo faccia.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from jenny.webui.commands import CommandContext


async def home_status(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.config.paths import get_workspace_path
    from jenny.runtime import home_folder

    state = await home_folder.state()
    state.update({"ok": True, "path": str(get_workspace_path())})
    return state


async def home_set_all_files(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.runtime import home_folder

    state = await home_folder.set_all_files(bool(params.get("enabled")))
    state["ok"] = True
    return state


HOME_COMMANDS = {
    "home.status": home_status,
    "home.setAllFiles": home_set_all_files,
}
