"""Il ponte verso Kotlin per il ciclo di vita del gateway (sonno e notifica).

Python sa *cosa* sta facendo il gateway (:mod:`jenny.runtime.lifecycle`); solo
Kotlin puo' togliere la notifica e fermare il service. Questo modulo porta la
fotografia di la', una volta ogni tanto, e non decide niente: la decisione sta
in un posto solo, e la prende ``KiraLifecycleBridge`` con la stessa regola di
:func:`jenny.runtime.lifecycle.decide`.

Fuori da Android (host, test, CI) non c'e' nessun ponte e ogni chiamata e' un
no-op silenzioso: il gateway si comporta come prima.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from loguru import logger

from jenny.runtime.context import get_android_context
from jenny.runtime.lifecycle import IdleReport


def _bridge(context: Any) -> Any:
    """L'istanza del ponte Kotlin. Importabile solo sotto Chaquopy."""
    from java import jclass  # type: ignore[import-not-found]

    return jclass("com.flagdizero.jenny.KiraLifecycleBridge")(context)


async def sync(report: IdleReport) -> str:
    """Manda la fotografia a Kotlin. Non solleva mai: un ponte rotto non deve
    fermare il tick che lo ha chiamato."""
    context = get_android_context()
    if context is None:
        return ""
    payload = json.dumps(report.as_dict(), ensure_ascii=False)
    try:
        bridge = await asyncio.to_thread(_bridge, context)
        return str(await asyncio.to_thread(bridge.sync, payload))
    except Exception:
        logger.opt(exception=True).debug("Lifecycle bridge call failed")
        return ""
