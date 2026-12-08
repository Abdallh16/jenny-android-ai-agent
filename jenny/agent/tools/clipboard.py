"""``clipboard_*`` — gli appunti di Kira: **suoi**, non quelli del telefono.

Perche' non il clipboard di Android: quello e' dell'utente, tiene **una cosa
sola** alla volta, e la pagina che ha il fuoco se lo riprende quando vuole. A
lei serve un posto suo dove mettere via piu' cose — un blocco di codice, un
testo, un link — e ritrovarle al turno dopo, e dopo un riavvio. Chiesto
l'08/12/2026: «she should have her own clipboard — a store she copies into,
holding many code snippets, kept across messages and across app restarts».

Vive in un file dentro la cartella dati dell'app
(``<workspace>/.jenny/clipboard/entries.json``): sopravvive ai riavvii, non
aggiunge un database, e non aggiunge UI — si legge e si scrive dai tool.
Niente di questo tocca il clipboard di sistema: ``browser_copy_code`` continua
a metterci il codice per l'utente, e da oggi lo mette **anche** qui.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.agent.tools.base import Tool, tool_parameters
from jenny.agent.tools.result import is_error_text
from jenny.agent.tools.schema import StringSchema, tool_parameters_schema
from jenny.security.workspace_access import READONLY_TOOL_REFUSAL, current_turn_is_readonly
from jenny.utils.helpers import ensure_dir
from jenny.utils.path import atomic_write, safe_expanduser

STORE_DIR = "clipboard"
STORE_FILE = "entries.json"

#: Il telefono e' un J6 da 1.5 GB: il tetto e' basso di proposito. Una voce
#: enorme non e' un appunto, e' un file: si esporta.
MAX_ENTRIES = 200
MAX_ENTRY_CHARS = 400_000
#: Quanto se ne legge in un colpo. Il resto non si perde: e' nel file, e
#: ``clipboard_export`` lo scrive intero.
READ_CHARS = 20_000

#: Un nome e' un indirizzo, non una frase: lettere, cifre, trattini — anche in
#: arabo, che e' la lingua dell'utente (``\\w`` da solo non basta: qui si
#: tiene l'intervallo arabo esplicito).
_SLUG_BAD = re.compile(r"[^0-9A-Za-z\u0600-\u06FF\u0750-\u077F_-]+")

#: Un lucchetto di *thread*, non di asyncio: dentro non c'e' nessun await
#: (solo lettura e scrittura di un file), e una primitiva asyncio in una
#: globale di modulo lega il primo event loop e non si lascia ereditare da un
#: secondo ``asyncio.run`` (v. tests/runtime/test_loop_bound_globals.py).
_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _slug(title: str) -> str:
    """Il nome di una voce: ``"AI Studio fetch"`` -> ``ai-studio-fetch``."""
    slug = _SLUG_BAD.sub("-", (title or "").strip()).strip("-_")
    slug = re.sub(r"-{2,}", "-", slug)
    return slug[:60].strip("-_")


class _Store:
    """Le voci su disco: un file JSON, letto e riscritto intero.

    Non un database: le voci sono poche (``MAX_ENTRIES``), e un file che si
    legge con ``cat`` e' anche il modo in cui l'utente puo' recuperarle se
    qualcosa va storto. La scrittura e' atomica, quindi un riavvio a meta' non
    lascia un file troncato.
    """

    def __init__(self, workspace: str | Path) -> None:
        self._root = safe_expanduser(str(workspace)) / ".jenny" / STORE_DIR
        self._path = self._root / STORE_FILE

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> list[dict[str, Any]]:
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        except OSError as exc:
            logger.error("clipboard: could not read {} ({})", self._path, exc)
            return []
        try:
            data = json.loads(raw)
        except ValueError:
            # Il file resta dov'è: è l'unica copia, e riscriverlo sopra
            # butterebbe via delle voci per un errore di lettura.
            logger.error("clipboard: {} is not JSON; starting empty", self._path)
            return []
        entries = data.get("entries") if isinstance(data, dict) else data
        if not isinstance(entries, list):
            return []
        return [
            entry
            for entry in entries
            if isinstance(entry, dict) and entry.get("name") and isinstance(entry.get("text"), str)
        ]

    def write(self, entries: list[dict[str, Any]]) -> None:
        ensure_dir(self._root)
        payload = json.dumps({"version": 1, "entries": entries}, ensure_ascii=False, indent=1)
        atomic_write(self._path, payload.encode("utf-8"))

    def find(self, entries: list[dict[str, Any]], ref: str) -> dict[str, Any] | None:
        """Trova una voce per nome esatto, o per inizio di nome se e' unico."""
        wanted = (ref or "").strip()
        if not wanted:
            return None
        folded = wanted.casefold()
        for entry in entries:
            if str(entry["name"]).casefold() == folded:
                return entry
        prefixed = [e for e in entries if str(e["name"]).casefold().startswith(folded)]
        return prefixed[0] if len(prefixed) == 1 else None


def next_free_name(workspace: str | Path, base: str) -> str:
    """Un nome libero che parte da *base*: ``code``, poi ``code-2``, ``code-3``…

    Serve a chi salva senza chiedere un nome (``browser_copy_code``): due
    blocchi di codice presi dalla stessa pagina non devono sovrascriversi —
    sarebbe la copia che sparisce senza che nessuno l'abbia cancellata.
    """
    taken = {str(entry["name"]) for entry in _Store(workspace).load()}
    if base not in taken:
        return base
    for n in range(2, MAX_ENTRIES + 2):
        candidate = f"{base}-{n}"
        if candidate not in taken:
            return candidate
    return f"{base}-{uuid.uuid4().hex[:6]}"


class _ClipboardTool(Tool):
    _scopes = {"core", "subagent"}

    def __init__(self, workspace: str | Path) -> None:
        self._workspace = safe_expanduser(str(workspace))
        self._store = _Store(self._workspace)

    @classmethod
    def create(cls, ctx: Any) -> Tool:
        return cls(workspace=ctx.workspace)

    @staticmethod
    def _missing(ref: str, entries: list[dict[str, Any]]) -> str:
        known = ", ".join(str(e["name"]) for e in entries[:12]) or "nothing yet"
        return f"Error: no entry called {ref!r} in your clipboard (you have: {known})"


@tool_parameters(
    tool_parameters_schema(
        title=StringSchema(
            "A short name for this entry, in the user's words or the language of the content "
            "(e.g. 'python fetch', 'رابط الدفع'). Becomes the name you use to read it back."
        ),
        text=StringSchema("The content to keep: a code block, some text, a URL."),
        kind=StringSchema(
            "Optional: 'code', 'text' or 'link'. Only a label, used when listing."
        ),
        source=StringSchema(
            "Optional: where it came from — a page address, a file, 'the user'. So you can say "
            "later where a snippet belongs."
        ),
        required=["title", "text"],
    )
)
class ClipboardSaveTool(_ClipboardTool):
    """Mette una cosa negli appunti **suoi**, con un nome."""

    name = "clipboard_save"
    description = (
        "Save something into YOUR OWN clipboard: a store that belongs to this app, holds many "
        "entries at once, and survives restarts and new conversations. This is NOT the phone's "
        "clipboard — nothing here appears when the user pastes, and the phone's clipboard "
        "never overwrites it. Use it to keep a code snippet, a piece of text or a link for "
        "later. Give it a short title: that title is how you read, export or delete it later. "
        "Saving again with the same title replaces that entry. Use `browser_copy_code` to put "
        "the page's code in here without copying it by hand."
    )

    async def execute(self, title: str, text: str, kind: str = "", source: str = "",
                      **kwargs: Any) -> str:
        if current_turn_is_readonly():
            return READONLY_TOOL_REFUSAL
        body = text if isinstance(text, str) else str(text)
        if not body.strip():
            return "Error: there is nothing to save (text is empty)"
        if len(body) > MAX_ENTRY_CHARS:
            return (
                f"Error: {len(body)} characters is too much for one entry (limit "
                f"{MAX_ENTRY_CHARS}). Save the part you need, or write the whole thing to a "
                "file with the filesystem tools."
            )
        label = _slug(title) or f"snippet-{uuid.uuid4().hex[:6]}"
        entry_kind = (kind or "").strip().lower() or (
            "link" if body.strip().startswith(("http://", "https://")) and "\n" not in body.strip()
            else "text"
        )
        with _lock:
            entries = self._store.load()
            now = _now()
            existing = next((e for e in entries if e["name"] == label), None)
            if existing is None:
                if len(entries) >= MAX_ENTRIES:
                    return (
                        f"Error: your clipboard already holds {MAX_ENTRIES} entries. Delete one "
                        "with `clipboard_delete`, or export it to a file first."
                    )
                entries.append({
                    "name": label,
                    "kind": entry_kind,
                    "text": body,
                    "source": (source or "").strip(),
                    "created_at": now,
                    "updated_at": now,
                })
            else:
                existing.update({
                    "kind": entry_kind,
                    "text": body,
                    "source": (source or "").strip() or existing.get("source", ""),
                    "updated_at": now,
                })
            try:
                self._store.write(entries)
            except OSError as exc:
                return f"Error: could not write the clipboard: {exc}"
        head = body.strip().splitlines()[0][:70]
        return (
            f"{'Updated' if existing else 'Saved'} {label!r} in your clipboard "
            f"({len(body)} characters, {entry_kind})"
            + (f", from {source.strip()}" if source.strip() else "")
            + f" — it starts with: {head}. It stays there across turns and restarts; "
            "`clipboard_list` shows everything, `clipboard_export` writes it out as a file."
        )


@tool_parameters(tool_parameters_schema())
class ClipboardListTool(_ClipboardTool):
    """Elenca quello che c'e' nei suoi appunti."""

    name = "clipboard_list"
    description = (
        "List the entries in YOUR OWN clipboard (the app's store, not the phone's). Shows each "
        "entry's name, kind, size, when it was saved, where it came from and its first line. "
        "Use it before saying you have nothing kept, and to find the name to read or export."
    )

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, **kwargs: Any) -> str:
        entries = self._store.load()
        if not entries:
            return "Your clipboard is empty."
        lines = [f"Your clipboard holds {len(entries)} entr{'y' if len(entries) == 1 else 'ies'}:"]
        for entry in entries:
            head = entry["text"].strip().splitlines()[0][:60] if entry["text"].strip() else ""
            bits = [str(entry.get("kind") or "text"), f"{len(entry['text'])} chars"]
            if entry.get("created_at"):
                bits.append(f"saved {str(entry['created_at'])[:10]}")
            if entry.get("source"):
                bits.append(f"from {entry['source']}")
            lines.append(f"- {entry['name']} ({', '.join(bits)}): {head}")
        return "\n".join(lines)


@tool_parameters(
    tool_parameters_schema(
        name=StringSchema("The entry's name, as `clipboard_list` shows it (a unique beginning is enough)."),
        required=["name"],
    )
)
class ClipboardReadTool(_ClipboardTool):
    """Rilegge una voce."""

    name = "clipboard_read"
    description = (
        "Read one entry back from YOUR OWN clipboard by name. Long entries come back cut at "
        f"{READ_CHARS} characters — the whole thing is still in the store, and "
        "`clipboard_export` writes it out as a file."
    )

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, name: str, **kwargs: Any) -> str:
        entries = self._store.load()
        entry = self._store.find(entries, name)
        if entry is None:
            return self._missing(name, entries)
        text = entry["text"]
        header = f"# {entry['name']} ({entry.get('kind') or 'text'}, {len(text)} characters"
        if entry.get("source"):
            header += f", from {entry['source']}"
        header += ")"
        if len(text) <= READ_CHARS:
            return f"{header}\n\n{text}"
        return (
            f"{header}\n\nThe entry is longer than {READ_CHARS} characters: this is the "
            f"beginning. `clipboard_export` writes the whole thing to a file.\n\n"
            f"{text[:READ_CHARS]}\n…"
        )


@tool_parameters(
    tool_parameters_schema(
        name=StringSchema("The entry's name to remove from your clipboard."),
        required=["name"],
    )
)
class ClipboardDeleteTool(_ClipboardTool):
    """Toglie una voce dai suoi appunti."""

    name = "clipboard_delete"
    description = (
        "Delete one entry from YOUR OWN clipboard by name. It removes only that entry — nothing "
        "else in the app is touched. Export it first with `clipboard_export` if the user might "
        "still want it as a file."
    )

    async def execute(self, name: str, **kwargs: Any) -> str:
        if current_turn_is_readonly():
            return READONLY_TOOL_REFUSAL
        with _lock:
            entries = self._store.load()
            entry = self._store.find(entries, name)
            if entry is None:
                return self._missing(name, entries)
            remaining = [e for e in entries if e["name"] != entry["name"]]
            try:
                self._store.write(remaining)
            except OSError as exc:
                return f"Error: could not write the clipboard: {exc}"
        return (
            f"Deleted {entry['name']!r} from your clipboard "
            f"({len(remaining)} entr{'y' if len(remaining) == 1 else 'ies'} left)."
        )


@tool_parameters(
    tool_parameters_schema(
        name=StringSchema("The entry's name to write out as a file."),
        filename=StringSchema(
            "Optional filename, extension included (e.g. 'fetch.py'). Defaults to the entry's "
            "name with .txt."
        ),
        required=["name"],
    )
)
class ClipboardExportTool(_ClipboardTool):
    """Scrive una voce come file vero, dove finiscono gli altri salvataggi."""

    name = "clipboard_export"
    description = (
        "Write one entry of YOUR OWN clipboard out as a real file on the phone: it lands in "
        "the app's downloads folder and in the phone's visible folder (Pictures/Kira), the same "
        "place `download_file` saves to, so the user can open it and send it. Use it when the "
        "user wants the code or the text as a file, or asks where it went."
    )

    async def execute(self, name: str, filename: str = "", **kwargs: Any) -> str:
        if current_turn_is_readonly():
            return READONLY_TOOL_REFUSAL
        entries = self._store.load()
        entry = self._store.find(entries, name)
        if entry is None:
            return self._missing(name, entries)
        # La stessa strada di ``download_file``: ``downloads/`` nel workspace,
        # poi la copia best-effort nella cartella visibile del telefono. Non una
        # seconda implementazione, che divergerebbe alla prima correzione.
        from jenny.agent.tools.download import DownloadFileTool

        target = (filename or "").strip() or f"{entry['name']}.txt"
        saved = await DownloadFileTool(self._workspace).save_bytes(
            target, entry["text"].encode("utf-8"), url=str(entry.get("source") or ""),
        )
        if is_error_text(saved):
            return saved
        return f"{entry['name']!r} written out as a file. {saved}"


TOOLS = [
    ClipboardSaveTool,
    ClipboardListTool,
    ClipboardReadTool,
    ClipboardDeleteTool,
    ClipboardExportTool,
]
