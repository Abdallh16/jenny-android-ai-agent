"""L'ultimo stato noto dei server MCP, per chi lo mostra senza poter chiedere.

``McpManager`` sa, in un dato momento, quali server rispondono, quali no e
quanti tool porta ciascuno — ma vive dentro il turno dell'agente e la WebUI non
ha un modo onesto di raggiungerlo. Questo modulo e' il registro che colma quel
buco: ``sync()`` ci scrive a ogni giro, la schermata Impostazioni legge.

Non e' la verita' in tempo reale ed e' meglio che fingerlo: ogni voce porta
l'ora dell'ultimo controllo, e la schermata dice "mai controllato" quando non
c'e' niente da mostrare. Un registro in memoria e non su disco: dopo un riavvio
non sappiamo piu' nulla, che e' esattamente quel che e' successo.
"""

from __future__ import annotations

import time
from typing import Any

_STATE: dict[str, dict[str, Any]] = {}

READY = "ready"
NEEDS_SIGN_IN = "needs_sign_in"
ERROR = "error"


def record(server: str, status: str, tools: int = 0, detail: str = "") -> None:
    """Segna lo stato di un server dopo un giro di scoperta."""
    _STATE[server] = {
        "status": status,
        "tools": int(tools),
        "detail": detail,
        "checked_at": time.time(),
    }


def forget(server: str) -> None:
    """Un server rimosso non deve restare qui a raccontare di essere vivo."""
    _STATE.pop(server, None)


def snapshot() -> dict[str, dict[str, Any]]:
    """Una copia: chi legge non puo' modificare lo stato di chi scrive."""
    return {name: dict(value) for name, value in _STATE.items()}
