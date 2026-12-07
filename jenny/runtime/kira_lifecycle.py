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


async def state() -> dict[str, Any]:
    """Lo stato del sonno salvato da Kotlin: dorme, perche', e quando torna.

    Serve alla riga in Impostazioni (``gateway.status``). Il valore piu'
    importante e' ``nextDueMs``: e' la scadenza che ``sleepIfIdle`` scrive su
    disco, cioe' l'unico motivo per cui un riavvio del telefono sa ancora
    quando rimettere su il gateway. Fuori da Android (host, test) non c'e'
    nessun ponte, e la risposta e' vuota.
    """
    context = get_android_context()
    if context is None:
        return {}
    try:
        bridge = await asyncio.to_thread(_bridge, context)
        raw = str(await asyncio.to_thread(bridge.sleepState))
        return json.loads(raw) if raw else {}
    except Exception:
        logger.opt(exception=True).debug("Sleep state bridge call failed")
        return {}


async def set_keep_awake(enabled: bool) -> bool:
    """Accende o spegne "resta su per Telegram". Ritorna il valore salvato.

    La preferenza e' di Kotlin e non del config: la leggono le sei strade di
    riavvio, che girano prima che Python esista (boot, watchdog, WorkManager).
    """
    context = get_android_context()
    if context is None:
        return False
    try:
        bridge = await asyncio.to_thread(_bridge, context)
        raw = str(await asyncio.to_thread(bridge.setKeepAwake, bool(enabled)))
        return bool(json.loads(raw).get("keepAwake")) if raw else False
    except Exception:
        logger.opt(exception=True).debug("Keep-awake bridge call failed")
        return False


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
