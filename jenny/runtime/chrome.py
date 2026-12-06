"""Il lato Python di ``KiraChromeBridge``: il ripiego Chrome.

Il motore sta in Kotlin (``KiraChromeService``/``KiraChromeEngine``): legge
l'albero di accessibilità di Chrome, numera ciò che si può toccare, agisce sui
numeri. Qui c'è solo il ponte, con lo stesso schema di ``runtime/phone.py``:
nessuna decisione, nessuna formattazione.

Fuori da Android — o con il servizio spento — ogni chiamata torna una frase che
lo dice, e non solleva: un tool che risponde "non disponibile" è meglio di un
turno che si rompe.
"""

from __future__ import annotations

from typing import Any

from jenny.runtime.chaquopy_bridge import BridgeCache
from jenny.runtime.context import get_android_context

_BRIDGE = BridgeCache("com.flagdizero.jenny.KiraChromeBridge")

# Le chiamate brevi: stato, un tocco. Il margine è per un telefono sotto carico.
_SHORT_TIMEOUT_S = 20

# Aprire una pagina aspetta il caricamento, e una serie di passi aspetta che lo
# schermo si fermi dopo ognuno: il tetto è quello di un'azione lunga.
_ACT_TIMEOUT_S = 90

NO_ANDROID = (
    "Error: Chrome mode needs the Android app. It is not available here, so use the "
    "browser_* tools or web_fetch instead."
)


def reset_chrome_state() -> None:
    """Butta il bridge in cache a un nuovo start del gateway."""
    _BRIDGE.reset()


def _resolve_bridge_class() -> Any:
    """Seam per i test, come ``screen._resolve_bridge_class``."""
    return _BRIDGE.resolve_class()


async def _get_bridge(context: Any) -> Any:
    return await _BRIDGE.get(context, resolve=_resolve_bridge_class)


async def _call(method: str, *args: Any, timeout: float = _SHORT_TIMEOUT_S, default: Any = None) -> Any:
    return await _BRIDGE.call(_get_bridge, get_android_context(), method, *args, timeout=timeout, default=default)


async def state() -> str:
    """``"on"``, ``"off"`` o ``"unavailable"`` (niente Android)."""
    value = await _call("state")
    return str(value) if value else "unavailable"


async def open(url: str) -> str:
    return str(await _call("open", url, timeout=_ACT_TIMEOUT_S, default=NO_ANDROID))


async def snapshot() -> str:
    return str(await _call("snapshot", timeout=_ACT_TIMEOUT_S, default=NO_ANDROID))


async def read_page(max_chars: int = 60000) -> str:
    return str(await _call("readPage", max_chars, timeout=_ACT_TIMEOUT_S, default=NO_ANDROID))


async def click(ref: int) -> str:
    return str(await _call("click", ref, timeout=_ACT_TIMEOUT_S, default=NO_ANDROID))


async def type_text(ref: int, text: str) -> str:
    return str(await _call("type", ref, text, timeout=_ACT_TIMEOUT_S, default=NO_ANDROID))


async def press_enter(ref: int = -1) -> str:
    return str(await _call("enter", ref, timeout=_ACT_TIMEOUT_S, default=NO_ANDROID))


async def scroll(forward: bool = True) -> str:
    return str(await _call("scroll", forward, timeout=_ACT_TIMEOUT_S, default=NO_ANDROID))


async def back() -> str:
    return str(await _call("back", timeout=_ACT_TIMEOUT_S, default=NO_ANDROID))


async def return_to_app() -> str:
    return str(await _call("returnToApp", default=NO_ANDROID))


async def open_settings() -> str:
    return str(await _call("openSettings", default=NO_ANDROID))
