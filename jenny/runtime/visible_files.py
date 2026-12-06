"""La cartella che l'utente vede: ``Download/Kira``.

Il workspace di Jenny resta privato (istantanee, backup, confine dei tool): qui
si mette una **copia** di ciò che l'utente chiede di avere in mano. Il lato
Kotlin (``KiraFilesBridge``) scrive via ``MediaStore``, quindi senza chiedere
nessun permesso di archiviazione su Android 10+.

Le chiamate di esportazione non devono mai far fallire il lavoro vero: se la
copia non riesce, il file resta nel workspace e la frase lo dice.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from loguru import logger

from jenny.runtime.chaquopy_bridge import BridgeCache
from jenny.runtime.context import get_android_context

_BRIDGE = BridgeCache("com.flagdizero.jenny.KiraFilesBridge")

_TIMEOUT_S = 60

NO_ANDROID = "Error: the visible phone folder exists only in the Android app."


def reset_visible_files_state() -> None:
    _BRIDGE.reset()


def _resolve_bridge_class() -> Any:
    return _BRIDGE.resolve_class()


async def _get_bridge(context: Any) -> Any:
    return await _BRIDGE.get(context, resolve=_resolve_bridge_class)


async def _call(method: str, *args: Any, timeout: float = _TIMEOUT_S, default: Any = None) -> Any:
    return await _BRIDGE.call(_get_bridge, get_android_context(), method, *args, timeout=timeout, default=default)


async def folder() -> str:
    value = await _call("folder")
    return str(value) if value else "Download/Kira"


async def export(path: Path, name: str = "") -> str:
    """Copia *path* in ``Download/Kira``. Torna la frase per il modello."""
    return str(await _call("export", str(path), name, default=NO_ANDROID))


async def open_downloads() -> str:
    return str(await _call("openDownloads", default=NO_ANDROID))


async def export_quietly(path: Path, name: str = "") -> str | None:
    """Copia best-effort dopo un download.

    Non solleva e non cambia l'esito del download: torna la frase da mostrare se
    la copia è riuscita, ``None`` se non c'era Android o non si è potuta fare.
    """
    try:
        if get_android_context() is None:
            return None
        result = await export(path, name)
        if result.startswith("Error"):
            logger.info("visible folder: copy of {} skipped: {}", path.name, result)
            return None
        return result
    except Exception as exc:  # noqa: BLE001
        logger.info("visible folder: copy of {} failed: {}", path.name, exc)
        return None
