"""La casa di Kira: guardarla, spostare, copiare, cancellare — senza uscirne.

Il 07/12/2026 l'utente ha chiesto una casa per lei: una cartella sua, con la sua
memoria, i suoi tool, i suoi download, le sue skill, i suoi appunti. Il posto
esiste già da sempre (``filesDir/workspace``, creato a ogni avvio) e i tool che
lo leggono e lo scrivono pure (``read_file``, ``write_file``, ``edit_file``,
``list_dir``, ``download_file``). Quello che mancava è **muoverlo**: spostare,
copiare, rinominare, cancellare, e vedere la propria casa tutta insieme invece
che una ``list_dir`` per volta.

Quattro decisioni che si leggono nel codice:

- **Niente si cancella davvero.** ``file_delete`` sposta in ``.trash/<data>/``
  tenendo il percorso originale in un ``.where`` accanto: una cartella svuotata
  per sbaglio si ritrova. Il cestino si svuota da sé dopo trenta giorni, e non
  è un tool: è una passata all'avvio (``sweep_trash``).
- **Il confine è la casa.** Ogni percorso si risolve e si confronta con la radice
  dopo ``resolve()``, così un ``..`` o un collegamento simbolico non portano
  fuori. L'unica porta verso il resto del telefono è una scelta dell'utente (il
  selettore di file), e con l'interruttore «tutti i file» acceso — spento di
  serie, e chi lo accende sa cosa sta dando — la radice si allarga alla memoria
  condivisa.
- **Quel che non è suo non si tocca.** ``memory/``, ``tools/``, ``skills/``,
  ``agent/``, ``.jenny/``, ``wikis/``, ``ui/`` e i file che dicono chi è
  (``config.json``, ``SOUL.md``, ``USER.md``, ``AGENTS.md``, ``BEHAVIOUR.md``)
  non si cancellano né si spostano da qui: hanno i loro tool, o li scrive
  l'utente. Vale anche per il cestino: un ``file_delete`` su ``memory/``
  risponde di no invece di svuotarla.
- **La casa si guarda con un albero, non con un elenco.** ``workspace_tree``
  rende le cartelle con quante cose contengono e i file con la loro misura: è
  quello che serve per dire «sei pieno di screenshot» senza leggere mille righe.
"""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.agent.tools.base import Tool, tool_parameters
from jenny.agent.tools.schema import (
    BooleanSchema,
    IntegerSchema,
    StringSchema,
    tool_parameters_schema,
)
from jenny.config.paths import get_workspace_path
from jenny.security.subagent_policy import check_write as check_subagent_write
from jenny.security.workspace_access import current_turn_is_readonly, current_write_root
from jenny.security.workspace_policy import ReadOnlyTurnError

# Il cestino, e per quanto tiene. Il nome è in inglese come le altre cartelle
# della casa (``downloads``, ``notes``, ``images``) e non è un tool: nessuno lo
# svuota a mano, si svuota da sé.
TRASH_DIR = ".trash"
TRASH_KEEP_DAYS = 30

# Quel che non si cancella e non si sposta da qui. Sono i posti che hanno un
# loro modo di essere scritti (la memoria ha i suoi tool, i quaderni hanno i
# loro) o che dicono chi è lei e chi è l'utente — e quei file li scrive lui.
PROTECTED_TOP = frozenset(
    {
        "memory",
        "tools",
        "skills",
        "agent",
        "wikis",
        "ui",
        ".jenny",
        TRASH_DIR,
        "config.json",
        "SOUL.md",
        "USER.md",
        "AGENTS.md",
        "BEHAVIOUR.md",
    }
)

# La radice quando l'utente ha acceso «tutti i file»: la memoria condivisa del
# telefono. Senza, la casa è l'unica radice.
SHARED_STORAGE = Path("/storage/emulated/0")

_MAX_TREE_ENTRIES = 500
_MAX_PREVIEW = 400


class HomePathError(ValueError):
    """Un percorso che non si può toccare. Il messaggio è per il modello."""


def home_root() -> Path:
    """La radice della sua casa: il workspace dell'installazione.

    Non crea niente: chi la chiama, se deve scrivere, crea la sottocartella che
    gli serve. La radice la crea ``android_entry`` all'avvio, una volta sola e
    fuori da ogni sandbox — è la stessa regola di ``get_workspace_path``.
    """
    return get_workspace_path()


def write_root() -> Path:
    """Dove si scrive **adesso**: la casa, o la cartella del quaderno aperto.

    Dentro un quaderno la radice del turno è la sua cartella, e i file si
    spostano lì: leggere dalla casa va bene, scrivere no. È la stessa nozione di
    ``current_write_root`` che usano gli altri tool.
    """
    return current_write_root(home_root())


def all_files_enabled() -> bool:
    """L'interruttore «tutti i file» dell'app, spento di serie.

    Sul telefono lo legge il lato Kotlin (``Environment.isExternalStorageManager``
    più la preferenza dell'utente); qui si chiede al runtime, e se non c'è
    Android — i test, il desktop — la risposta è no. Un errore non deve mai
    allargare un confine: nel dubbio, spento.
    """
    try:
        from jenny.runtime import home_folder

        return bool(home_folder.all_files())
    except Exception:  # noqa: BLE001
        return False


def roots() -> list[Path]:
    """Le radici consentite, in ordine di preferenza."""
    base = [home_root().resolve()]
    if all_files_enabled():
        try:
            shared = SHARED_STORAGE.resolve()
        except OSError:  # pragma: no cover - percorso che non esiste
            return base
        if shared.is_dir() and shared not in base:
            base.append(shared)
    return base


def _resolve(raw: str, *, must_exist: bool = False) -> Path:
    """Un percorso dell'utente, risolto e dentro una radice consentita.

    ``~`` e i percorsi relativi partono dalla casa. ``resolve()`` prima del
    confronto: un ``..`` che esce e un collegamento simbolico che punta fuori
    devono essere rifiutati **dopo** essere stati risolti, altrimenti il
    confronto guarda una stringa e non dove si finisce davvero.
    """
    text = str(raw or "").strip()
    if not text:
        raise HomePathError("no path given")
    candidate = Path(text).expanduser()
    if not candidate.is_absolute():
        candidate = write_root() / candidate
    try:
        target = candidate.resolve()
    except OSError as exc:
        raise HomePathError(f"cannot resolve {text!r}: {exc}") from exc
    allowed = roots()
    if not any(target == root or root in target.parents for root in allowed):
        where = "your home folder" if len(allowed) == 1 else "your home folder or the phone's shared storage"
        raise HomePathError(
            f"{text!r} is outside {where}. Use a path inside it, or ask the user to pick the file."
        )
    if must_exist and not target.exists():
        raise HomePathError(f"there is nothing at {text!r}")
    return target


def _relative(path: Path) -> str:
    """Il percorso come lo vede lei: relativo alla casa quando ci sta dentro."""
    root = home_root().resolve()
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _protected(path: Path) -> str | None:
    """Perché questo percorso non si cancella, o ``None`` se si può.

    Si guarda la **prima** parte dopo la radice: cancellare ``memory`` o
    ``memory/qualcosa`` è la stessa cosa, e nessuna delle due si fa.
    """
    root = home_root().resolve()
    try:
        rel = path.relative_to(root)
    except ValueError:
        return None  # fuori dalla casa: non è una sua cosa protetta
    if not rel.parts:
        return "that is your home folder itself"
    first = rel.parts[0]
    if first in PROTECTED_TOP:
        return (
            f"{first!r} is not yours to delete or move from here: it has its own tools, "
            "or the user writes it"
        )
    return None


def _refuse_if_protected(path: Path) -> None:
    reason = _protected(path)
    if reason:
        raise HomePathError(reason)


def _for_write(target: Path, *, tree: bool = False) -> None:
    """Il cancello di ogni scrittura della casa.

    Gli stessi controlli da cui passa ``write_file`` (``_resolve_write`` di
    ``filesystem.py``): un turno in sola lettura rifiuta **prima** di toccare il
    disco, e chi lavora sotto un registro (un aiutante, il turno di un passo di
    un piano) lascia qui il «prima» per l'annulla. Il 07/12/2026 questi cinque
    tool scrivevano senza passare da nessuno dei due, ed era il buco che
    ``tests/security`` ha trovato subito.

    Si **solleva** invece di rispondere una frase, come fa il cancello dei tool
    file: il rifiuto e' lo stesso, e chi chiama non deve poterlo dimenticare.
    *tree* per chi sposta o toglie una cartella intera.
    """
    if current_turn_is_readonly():
        raise ReadOnlyTurnError(f"refused write to {target}")
    check_subagent_write(target, tree=tree)


def _unique(target: Path) -> Path:
    """``name.ext`` → ``name (2).ext`` quando il nome è già preso."""
    if not target.exists():
        return target
    stem, suffix = target.stem, target.suffix
    for n in range(2, 100):
        candidate = target.with_name(f"{stem} ({n}){suffix}")
        if not candidate.exists():
            return candidate
    raise HomePathError(f"too many files called {target.name}")


def _size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} kB"
    return f"{n / (1024 * 1024):.1f} MB"


def _count(path: Path) -> tuple[int, int]:
    """(file, cartelle) dentro *path*, senza scendere nei collegamenti."""
    files = dirs = 0
    for _root, dirnames, filenames in os.walk(path, followlinks=False):
        dirs += len(dirnames)
        files += len(filenames)
    return files, dirs


def _tree(path: Path, depth: int, budget: list[int], prefix: str, lines: list[str]) -> None:
    """Riga per riga, con un tetto: un albero senza tetto è un log."""
    try:
        entries = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    except OSError as exc:
        lines.append(f"{prefix}(unreadable: {exc.strerror or exc})")
        return
    for entry in entries:
        if budget[0] <= 0:
            lines.append(f"{prefix}… (more, cut here)")
            return
        budget[0] -= 1
        name = entry.name + ("/" if entry.is_dir() else "")
        if entry.is_symlink():
            lines.append(f"{prefix}{name} → {os.readlink(entry)} (link, not followed)")
            continue
        if entry.is_dir():
            files, dirs = _count(entry)
            lines.append(f"{prefix}{name} ({files} files, {dirs} folders)")
            if depth > 1:
                _tree(entry, depth - 1, budget, prefix + "  ", lines)
            continue
        try:
            size = _size(entry.stat().st_size)
        except OSError:
            size = "?"
        lines.append(f"{prefix}{name} ({size})")


HOME_FOLDERS = ("tools", "notes", "images", TRASH_DIR)


def ensure_home() -> list[str]:
    """Crea le cartelle di partenza e svuota il cestino scaduto. Idempotente.

    Chiamata all'avvio (``android_entry``), prima che il gateway parta: e' il
    momento in cui la casa prende la sua forma, e ``HOME.md`` — creato dallo
    stesso giro di template — puo' finalmente dire il vero.
    """
    root = home_root()
    created: list[str] = []
    for name in HOME_FOLDERS:
        target = root / name
        if not target.is_dir():
            try:
                target.mkdir(parents=True, exist_ok=True)
                created.append(name)
            except OSError:  # pragma: no cover - disco pieno, permessi
                logger.opt(exception=True).debug("Could not create {}", target)
    try:
        sweep_trash()
    except Exception:  # noqa: BLE001
        logger.opt(exception=True).debug("Could not sweep the trash")
    return created


def sweep_trash(now: float | None = None) -> int:
    """Svuota il cestino di quel che è più vecchio di :data:`TRASH_KEEP_DAYS`.

    Si chiama all'avvio, non da un tool: il cestino non è una cosa che l'utente
    debba ricordarsi. Torna quanti giorni ha buttato via.
    """
    trash = home_root() / TRASH_DIR
    if not trash.is_dir():
        return 0
    moment = time.time() if now is None else now
    dropped = 0
    for day in trash.iterdir():
        if not day.is_dir():
            continue
        try:
            age = (moment - day.stat().st_mtime) / 86400
        except OSError:
            continue
        if age < TRASH_KEEP_DAYS:
            continue
        try:
            shutil.rmtree(day)
            dropped += 1
        except OSError as exc:  # pragma: no cover - permessi strani
            logger.info("trash: could not remove {}: {}", day, exc)
    return dropped


class _HomeTool(Tool):
    """Base comune: la casa, il confine, e lo stesso interruttore dei file."""

    @classmethod
    def enabled(cls, ctx: Any) -> bool:
        return ctx.config.file.enable

    @classmethod
    def disabled_reason(cls, ctx: Any) -> str | None:
        if not ctx.config.file.enable:
            return "file tools are off (tools.file.enable in config.json)"
        return None

    @classmethod
    def create(cls, ctx: Any) -> Tool:
        return cls()


@tool_parameters(
    tool_parameters_schema(
        path=StringSchema("folder to look at, relative to your home (default: the whole home)"),
        depth=IntegerSchema(description="how many levels to show (default 2)", minimum=1, maximum=4),
    )
)
class WorkspaceTreeTool(_HomeTool):
    """Mostra la casa come un albero: cartelle, file, misure."""

    name = "workspace_tree"
    description = (
        "Show your own folder as a tree: every folder with how much is inside, every file "
        "with its size. Start here instead of listing one folder at a time — it is one call "
        "and it tells you what is where."
    )

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, path: str = "", depth: int = 2, **kwargs: Any) -> str:
        try:
            target = _resolve(path) if path else home_root().resolve()
        except HomePathError as exc:
            return f"Error: {exc}"
        if not target.exists():
            return f"Error: there is nothing at {path!r}"
        if target.is_file():
            return f"{_relative(target)} ({_size(target.stat().st_size)})"
        levels = max(1, min(4, int(depth or 2)))
        lines: list[str] = [f"{_relative(target) or '.'}/"]
        _tree(target, levels, [_MAX_TREE_ENTRIES], "  ", lines)
        return "\n".join(lines)


@tool_parameters(
    tool_parameters_schema(
        source=StringSchema("what to move, relative to your home or absolute inside it"),
        destination=StringSchema("where it goes: a folder, or the new name"),
        required=["source", "destination"],
    )
)
class FileMoveTool(_HomeTool):
    """Sposta o rinomina. Mai fuori dalla casa."""

    name = "file_move"
    description = (
        "Move or rename a file or folder inside your folder. Use it to tidy up: sort downloads "
        "into images/ and notes/, rename what came out of a page, put a picture where it belongs. "
        "Nothing outside your folder, and memory/, tools/, skills/, agent/, wikis/, ui/, "
        "config.json, SOUL.md, USER.md, AGENTS.md, BEHAVIOUR.md do not move."
    )

    async def execute(self, source: str = "", destination: str = "", **kwargs: Any) -> str:
        try:
            src = _resolve(source, must_exist=True)
            _refuse_if_protected(src)
            dest_raw = _resolve(destination)
        except HomePathError as exc:
            return f"Error: {exc}"
        target = dest_raw / src.name if dest_raw.is_dir() else dest_raw
        if target.exists():
            return (
                f"Error: {_relative(target)} already exists. Move it somewhere else, or "
                "delete the one that is there first (it goes to the trash)."
            )
        _for_write(src, tree=src.is_dir())
        _for_write(target, tree=src.is_dir())
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(target))
        except OSError as exc:
            return f"Error: could not move it: {exc.strerror or exc}"
        return f"Moved {_relative(src)} → {_relative(target)}."


@tool_parameters(
    tool_parameters_schema(
        source=StringSchema("what to copy, relative to your home or absolute inside it"),
        destination=StringSchema("where the copy goes: a folder, or a new name"),
        required=["source", "destination"],
    )
)
class FileCopyTool(_HomeTool):
    """Copia un file o una cartella dentro la casa."""

    name = "file_copy"
    description = (
        "Copy a file or a folder inside your folder. For a copy of the same file with a new "
        "name use file_move, or this with a different destination."
    )

    async def execute(self, source: str = "", destination: str = "", **kwargs: Any) -> str:
        try:
            src = _resolve(source, must_exist=True)
            dest_raw = _resolve(destination)
        except HomePathError as exc:
            return f"Error: {exc}"
        target = dest_raw / src.name if dest_raw.is_dir() else dest_raw
        if target == src:
            return "Error: that is the same path: nothing to copy."
        target = _unique(target)
        _for_write(target, tree=src.is_dir())
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, target, symlinks=True)
            else:
                shutil.copy2(src, target)
        except OSError as exc:
            return f"Error: could not copy it: {exc.strerror or exc}"
        return f"Copied {_relative(src)} → {_relative(target)}."


@tool_parameters(
    tool_parameters_schema(
        path=StringSchema("what to remove, relative to your home or absolute inside it"),
        recursive=BooleanSchema(description="required to remove a folder that still has something in it"),
        required=["path"],
    )
)
class FileDeleteTool(_HomeTool):
    """Manda nel cestino. Niente sparisce per sempre."""

    name = "file_delete"
    description = (
        "Remove a file or folder. Nothing is erased: it goes to .trash/<date>/ with its original "
        "path recorded, so it can be put back, and the trash empties itself after 30 days. "
        "memory/, tools/, skills/, agent/, wikis/, ui/, config.json and the files that say who "
        "you and the user are cannot be removed this way — say so instead of insisting."
    )

    async def execute(self, path: str = "", recursive: bool = False, **kwargs: Any) -> str:
        try:
            target = _resolve(path, must_exist=True)
            _refuse_if_protected(target)
        except HomePathError as exc:
            return f"Error: {exc}"
        if target.is_dir() and not recursive and any(target.iterdir()):
            return (
                f"Error: {_relative(target)} still has something in it. If you really mean it, "
                "call again with recursive: true — it goes to the trash, not away."
            )
        _for_write(target, tree=target.is_dir())
        trash = home_root() / TRASH_DIR
        day = trash / time.strftime("%Y-%m-%d")
        stamp = time.strftime("%H%M%S")
        destination = day / f"{stamp}-{_relative(target).replace('/', '__')}"
        try:
            day.mkdir(parents=True, exist_ok=True)
            shutil.move(str(target), str(destination))
            (day / f"{destination.name}.where").write_text(str(target), encoding="utf-8")
        except OSError as exc:
            return f"Error: could not move it to the trash: {exc.strerror or exc}"
        return (
            f"Moved {_relative(target)} to {_relative(destination)} (the trash). "
            f"It stays there for {TRASH_KEEP_DAYS} days."
        )


@tool_parameters(
    tool_parameters_schema(path=StringSchema("the folder to create, relative to your home"), required=["path"])
)
class FileMkdirTool(_HomeTool):
    """Crea una cartella."""

    name = "file_mkdir"
    description = (
        "Create a folder inside your folder (parents too, if needed). Use it when a subject "
        "deserves its own place instead of another file in the root."
    )

    async def execute(self, path: str = "", **kwargs: Any) -> str:
        try:
            target = _resolve(path)
        except HomePathError as exc:
            return f"Error: {exc}"
        if target.exists():
            return f"{_relative(target)} already exists." if target.is_dir() else f"Error: {_relative(target)} is a file."
        _for_write(target)
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return f"Error: could not create it: {exc.strerror or exc}"
        return f"Created {_relative(target)}."


@tool_parameters(
    tool_parameters_schema(path=StringSchema("the file or folder to look at"), required=["path"])
)
class FileInfoTool(_HomeTool):
    """Misura, data, tipo, e per un file di testo le prime righe."""

    name = "file_info"
    description = (
        "What a file is: size, when it changed, whether it is text or an image, and the first "
        "lines if it is text. Cheaper than reading a whole file to find out what it is."
    )

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, path: str = "", **kwargs: Any) -> str:
        try:
            target = _resolve(path, must_exist=True)
        except HomePathError as exc:
            return f"Error: {exc}"
        try:
            stat = target.stat()
        except OSError as exc:
            return f"Error: {exc.strerror or exc}"
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(stat.st_mtime))
        if target.is_dir():
            files, dirs = _count(target)
            return f"{_relative(target)}/ — a folder: {files} files, {dirs} folders, changed {when}"
        kind = _kind(target)
        lines = [f"{_relative(target)} — {kind}, {_size(stat.st_size)}, changed {when}"]
        if kind == "text" and stat.st_size:
            try:
                head = target.read_text(encoding="utf-8", errors="replace")[:_MAX_PREVIEW]
            except OSError:
                head = ""
            if head.strip():
                lines.append("---")
                lines.append(head)
        return "\n".join(lines)


@tool_parameters(
    tool_parameters_schema(
        url=StringSchema("the page to save (http or https)"),
        path=StringSchema("where to put it, relative to your home (default: notes/<host>-<date>.md)"),
        required=["url"],
    )
)
class SavePageTextTool(_HomeTool):
    """Salva il testo leggibile di una pagina in un file della casa.

    ``web_fetch`` ha gia' un ``savedTo``, ma e' una **cache**: vive in
    ``.jenny/tool-results/web-pages/`` e si svuota da sola dopo qualche giorno.
    Questo e' l'altro mestiere — «tieni questa pagina», un file in ``notes/`` che
    resta, si ritrova con ``workspace_tree`` e si rilegge con ``read_file``.
    """

    name = "save_page_text"
    description = (
        "Save the readable text of a page into your own folder as a markdown file, so it is "
        "still there next week. Use it when he says keep this, or when you will need the page "
        "again: web_fetch's savedTo is a cache that gets cleaned up, this is a file you keep. "
        "It fetches the page plainly, so a page that only exists after JavaScript can come "
        "back thin — read that one with browser_read and write it with write_file instead."
    )

    async def execute(self, url: str = "", path: str = "", **kwargs: Any) -> str:
        address = str(url or "").strip()
        if not address.startswith(("http://", "https://")):
            return "Error: give me an http or https address."
        try:
            import httpx
        except Exception:  # pragma: no cover - il pacchetto c'e' sempre sul telefono
            return "Error: no HTTP client in this build."
        try:
            async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
                response = await client.get(
                    address, headers={"User-Agent": "Mozilla/5.0 (Linux; Android 10) Kira"}
                )
                response.raise_for_status()
                html = response.text
        except Exception as exc:  # noqa: BLE001
            return f"Error: could not fetch that page: {exc}"
        try:
            from jenny.agent.tools.page_text import extract

            text = extract(html, address)
        except Exception:  # noqa: BLE001
            text = ""
        if not text.strip():
            return (
                "Error: that page has no readable text — it probably needs JavaScript. "
                "Open it with browser_read and save it with write_file instead."
            )
        try:
            target = _resolve(path) if path else _default_note_path(address)
        except HomePathError as exc:
            return f"Error: {exc}"
        _for_write(target)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        except OSError as exc:
            return f"Error: could not write it: {exc.strerror or exc}"
        return f"Saved {len(text):,} characters of {address} to {_relative(target)}."


def _default_note_path(url: str) -> Path:
    """``notes/<host>-<data>.md``: si ritrova senza doversi ricordare il nome."""
    from urllib.parse import urlsplit

    host = (urlsplit(url).hostname or "page").replace(".", "-")[:40] or "page"
    return home_root() / "notes" / f"{host}-{time.strftime('%Y-%m-%d')}.md"


def _kind(path: Path) -> str:
    """Il tipo come lo direbbe una persona, non come lo dice ``mimetypes``."""
    suffix = path.suffix.lower()
    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".heic", ".avif"}:
        return "image"
    if suffix in {".mp4", ".mkv", ".webm", ".mov", ".3gp"}:
        return "video"
    if suffix in {".mp3", ".m4a", ".ogg", ".opus", ".wav", ".flac"}:
        return "audio"
    if suffix == ".pdf":
        return "PDF"
    if suffix in {".zip", ".tar", ".gz", ".7z", ".apk"}:
        return "archive"
    if suffix in {".md", ".txt", ".json", ".yaml", ".yml", ".csv", ".html", ".py", ".js", ".css"}:
        return "text"
    try:
        with path.open("rb") as handle:
            sample = handle.read(512)
    except OSError:
        return "file"
    if b"\x00" in sample:
        return "binary"
    return "text"


TOOLS = [
    WorkspaceTreeTool,
    SavePageTextTool,
    FileMoveTool,
    FileCopyTool,
    FileDeleteTool,
    FileMkdirTool,
    FileInfoTool,
]
