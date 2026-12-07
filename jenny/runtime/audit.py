"""Il registro di quel che Kira fa: ogni tool, con l'ora, gli argomenti, l'esito.

Il 07/12/2026 l'utente ha chiesto di poter **vedere** cosa fa la sua Kira. Non
per diffidenza: perche' un agente che sposta file e preme tasti deve poter
essere controllato senza leggere il logcat, che sul suo telefono non c'e'.

Quattro regole, e sono tutte nel codice qui sotto:

- **Una riga per chiamata, in JSON Lines.** ``<workspace>/.jenny/audit/tools.jsonl``
  — si legge con ``tail``, non serve un database, e un file troncato a meta'
  perde l'ultima riga e non tutto.
- **Niente segreti.** I valori sotto chiavi che nominano password, token, chiavi
  o carte si scrivono come ``***``: il registro e' leggibile dall'app, e un
  registro che copia una password e' un posto in piu' dove cercarla.
- **Corto.** Gli argomenti lunghi si tagliano a [MAX_VALUE]: il registro dice
  *cosa* e' stato chiesto, non contiene il documento.
- **Non rompe niente.** Un errore di scrittura si logga e si va avanti: il
  registro e' un testimone, non un guardiano. Nessuna chiamata fallisce perche'
  il registro non ha potuto scrivere.

La rotazione e' a due file: quando ``tools.jsonl`` supera [MAX_BYTES] diventa
``tools.1.jsonl`` (buttando il precedente) e se ne ricomincia uno. Due file
bastano per «l'ultima cosa che ha fatto» e «quella prima», che sono le due
domande che si fanno davvero.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.config.paths import get_data_dir

AUDIT_DIR = "audit"
AUDIT_FILE = "tools.jsonl"
AUDIT_ROTATED = "tools.1.jsonl"
MAX_BYTES = 2 * 1024 * 1024
MAX_VALUE = 240
MAX_ENTRIES = 200

# Le chiavi i cui valori non si scrivono mai. Il confronto e' per sottostringa,
# minuscolo: ``password``, ``newPassword``, ``api_key``, ``apiKey``, ``token``,
# ``secret``, ``card``, ``cvv``, ``otp``, ``pin``.
_SECRET_HINTS = (
    "password", "passwd", "token", "secret", "api_key", "apikey", "api-key",
    "card", "cvv", "cvc", "otp", "pin", "private_key", "authorization", "cookie",
)

_LOCK = threading.Lock()


def _path(name: str = AUDIT_FILE) -> Path:
    return get_data_dir() / AUDIT_DIR / name


def _redact(value: Any) -> Any:
    """Il valore come va scritto: corto, e senza segreti."""
    if isinstance(value, dict):
        return {str(k): ("***" if _is_secret(str(k)) else _redact(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact(item) for item in value[:20]]
    if isinstance(value, str):
        return value if len(value) <= MAX_VALUE else value[:MAX_VALUE] + "…"
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:MAX_VALUE]


def _is_secret(key: str) -> bool:
    lowered = key.lower()
    return any(hint in lowered for hint in _SECRET_HINTS)


def record(
    tool: str,
    params: Any = None,
    *,
    ok: bool = True,
    ms: int = 0,
    note: str = "",
) -> None:
    """Scrive una riga. Non solleva mai, non blocca mai a lungo."""
    entry = {
        "ts": int(time.time() * 1000),
        "tool": str(tool)[:80],
        "ok": bool(ok),
        "ms": int(ms),
        "args": _redact(params if isinstance(params, dict) else {}),
    }
    if note:
        entry["note"] = str(note)[:MAX_VALUE]
    line = json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"
    try:
        with _LOCK:
            path = _path()
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                if path.stat().st_size + len(line.encode()) > MAX_BYTES:
                    path.replace(_path(AUDIT_ROTATED))
            except FileNotFoundError:
                pass
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line)
    except Exception:  # noqa: BLE001
        logger.opt(exception=True).debug("Could not write the audit line for {}", tool)


def _read(name: str) -> list[dict[str, Any]]:
    path = _path(name)
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return []
    except Exception:  # noqa: BLE001
        logger.opt(exception=True).debug("Could not read {}", path)
        return []
    entries: list[dict[str, Any]] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            entries.append(parsed)
    return entries


def recent(limit: int = 50) -> list[dict[str, Any]]:
    """Le ultime righe, dalla piu' recente. Include il file ruotato."""
    count = max(1, min(MAX_ENTRIES, int(limit or 50)))
    entries = _read(AUDIT_FILE) + _read(AUDIT_ROTATED)
    entries.sort(key=lambda e: int(e.get("ts") or 0))
    return entries[-count:][::-1]
