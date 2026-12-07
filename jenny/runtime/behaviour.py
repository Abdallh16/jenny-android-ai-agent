"""Come lui vuole che lei si comporti: le sue parole, una riga per volta.

Il 07/12/2026 l'utente ha chiesto una schermata dove scrivere **lui** come deve
essere Kira — non per riscriverne la personalità, ma per aggiungerci la sua:
«لما أقول خلّص، اقفلي الشات». Quelle righe sono sue, non un'impostazione, e
finiscono nel prompt accanto a ``SOUL.md``, dopo: dove le due cose si
contraddicono vince lui.

Quattro regole, e il file le tiene tutte:

- **Un file, in chiaro, nella casa**: ``BEHAVIOUR.md``. Si legge con un editor,
  sopravvive agli aggiornamenti (è un file dell'utente, non un template di
  sistema: v. ``_USER_OWNED_TEMPLATES``), e non lo tocca nessun altro.
- **Append-only, con la data.** Ogni riga è ``- <data> — <testo>``: così lui
  vede *cosa ha aggiunto e quando*, che è la cosa che ha chiesto di vedere.
- **Si può togliere l'ultima** (``undo_last``) e si può **svuotare**
  (``clear``). Niente modifica in place: un elenco di righe è più facile da
  disfare di un testo riscritto.
- **Non cresce senza fine**: [MAX_ENTRIES] righe, e la più vecchia cade. Un
  file che entra nel prompt a ogni turno non può diventare un diario.

Chi scrive è **l'utente**, dalla schermata «سلوكها» (``webui.behaviour_commands``).
Non c'è un tool che permetta all'agente di scrivere qui: una riga che
l'agente aggiunge a se stesso è un'istruzione che nessuno ha dato.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.config.paths import get_workspace_path

FILE_NAME = "BEHAVIOUR.md"
MAX_ENTRIES = 100
MAX_TEXT = 400

_HEADER = (
    "# كيف تحب كيرا تتصرف\n\n"
    "<!-- سطور كتبها هو بنفسه من شاشة «سلوكها». الأحدث تحت. -->\n"
)


def path() -> Path:
    return get_workspace_path() / FILE_NAME


def _clean(text: str) -> str:
    """Una riga sola, senza spazi di troppo: il formato è una riga per voce."""
    collapsed = " ".join(str(text or "").split())
    return collapsed[:MAX_TEXT]


def entries() -> list[dict[str, Any]]:
    """Le voci, dalla più vecchia. Una riga che non è una voce si ignora."""
    try:
        raw = path().read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return []
    except OSError as exc:
        logger.warning("BEHAVIOUR.md is unreadable: {}", exc)
        return []
    found: list[dict[str, Any]] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped.startswith("- "):
            continue
        body = stripped[2:]
        when, _, text = body.partition(" — ")
        text = text.strip()
        if not text:
            when, text = "", body.strip()
        found.append({"at": when.strip(), "text": text})
    return found


def _write(items: list[dict[str, Any]]) -> None:
    lines = [_HEADER.rstrip("\n"), ""]
    for item in items:
        stamp = item.get("at") or ""
        lines.append(f"- {stamp} — {item['text']}" if stamp else f"- {item['text']}")
    target = path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError as exc:
        logger.warning("Could not write BEHAVIOUR.md: {}", exc)


def add(text: str, *, now: datetime | None = None) -> dict[str, Any] | None:
    """Aggiunge una voce. ``None`` se il testo è vuoto."""
    cleaned = _clean(text)
    if not cleaned:
        return None
    stamp = (now or datetime.now()).strftime("%Y-%m-%d %H:%M")
    items = entries()
    items.append({"at": stamp, "text": cleaned})
    if len(items) > MAX_ENTRIES:
        items = items[-MAX_ENTRIES:]
    _write(items)
    return items[-1]


def undo_last() -> bool:
    """Toglie l'ultima voce. ``False`` se non ce n'erano."""
    items = entries()
    if not items:
        return False
    _write(items[:-1])
    return True


def clear() -> None:
    """Svuota l'elenco, lasciando il file (e la sua intestazione)."""
    _write([])


def read_for_prompt() -> str:
    """Le voci come entrano nel prompt, o ``""`` se non ce ne sono.

    Con la data davanti: una richiesta scritta due mesi fa e una di stamattina
    non sono la stessa cosa, e il modello non ha altro modo di saperlo.
    """
    items = entries()
    if not items:
        return ""
    lines = []
    for item in items:
        stamp = item.get("at") or ""
        lines.append(f"- {stamp} — {item['text']}" if stamp else f"- {item['text']}")
    return "\n".join(lines)
