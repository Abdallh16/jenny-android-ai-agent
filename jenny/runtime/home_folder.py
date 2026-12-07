"""La casa di Kira, e il permesso che la allarga.

Il confine dei tool dei file e' ``home_files.py``; qui c'e' il ponte Kotlin che
dice due cose che Python non puo' sapere da solo:

- se l'utente ha acceso l'interruttore «tutti i file» (permesso di sistema
  **e** scelta salvata: v. ``HomeFilesBridge.allFiles``);
- quale sia la casa, quando serve nominarla.

Senza Android — i test, il desktop, il gateway in CI — la risposta e' sempre
«spento»: un errore non deve mai allargare un confine.
"""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Any

from loguru import logger

from jenny.runtime.chaquopy_bridge import BridgeCache
from jenny.runtime.context import get_android_context

_BRIDGE = BridgeCache("com.flagdizero.jenny.HomeFilesBridge")
_BUILD_LOCK = threading.Lock()
_TIMEOUT_S = 15

NO_ANDROID = "Error: this works only inside the Android app."


def reset_home_folder_state() -> None:
    """Butta il bridge a un nuovo start del gateway (v. ``android_entry``)."""
    _BRIDGE.reset()


def _instance() -> Any:
    """Il bridge, costruito al primo uso — **sincrono**.

    Non passa dal lock asincrono di :class:`BridgeCache` perche' chi lo chiama e'
    il confine dei tool, che e' sincrono: `Environment.isExternalStorageManager`
    non chiede il main thread, quindi una chiamata diretta va bene. Costruirne
    due in una corsa non fa danno (il secondo sovrascrive il primo).
    """
    cached = _BRIDGE.instance
    if cached is not None:
        return cached
    context = get_android_context()
    if context is None:
        return None
    with _BUILD_LOCK:
        if _BRIDGE.instance is None:
            _BRIDGE.instance = _BRIDGE.resolve_class()(context)
        return _BRIDGE.instance


def all_files() -> bool:
    """L'interruttore e' aperto adesso? Nel dubbio no."""
    bridge = _instance()
    if bridge is None:
        return False
    try:
        return bool(bridge.allFiles())
    except Exception:  # noqa: BLE001
        logger.opt(exception=True).debug("Could not read the all-files switch")
        return False


async def state() -> dict[str, Any]:
    """``{available, enabled, asked}`` per la riga in Impostazioni."""
    bridge = _instance()
    if bridge is None:
        return {"available": False, "enabled": False, "asked": False}
    try:
        raw = str(await asyncio.to_thread(bridge.state))
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:  # noqa: BLE001
        logger.opt(exception=True).debug("Could not read the home switch state")
        return {"available": False, "enabled": False, "asked": False}


async def set_all_files(enabled: bool) -> dict[str, Any]:
    """Accende o spegne. Accendendolo senza permesso apre la schermata giusta."""
    bridge = _instance()
    if bridge is None:
        return {"available": False, "enabled": False, "asked": False}
    try:
        raw = str(await asyncio.to_thread(bridge.setAllFiles, bool(enabled)))
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:  # noqa: BLE001
        logger.opt(exception=True).warning("Could not set the all-files switch")
        return await state()
