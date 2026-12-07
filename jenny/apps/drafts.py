"""Il banco di lavoro del tool ``app``: dove un'app si prepara prima di esistere.

Un'app nasce e cambia **solo se funziona**. Il tool ``app`` scrive i file in
``apps/.drafts/<slug>/`` (la cartella col punto non la vede ``scan_apps``: una
bozza non ha tool e non compare nella pagina App), la valida, gira il lettore
una volta, e se tutto va la **promuove** subito: diventa l'app, o la sua
versione nuova. Se no la bozza resta lì, per correggerla con ``edit``, e l'app
di prima — se c'era — continua a girare com'era.

Non c'è nessuna prova da approvare (tolta il 06/10/2026, decisione
dell'utente): un'app che non piace si butta, e il cestino la tiene.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from jenny.apps.manifest import SLUG_RE, LoadedApp, load_app

DRAFTS_DIRNAME = ".drafts"
# I file che fanno il codice di un'app; il resto (dati, note) no.
CODE_FILES = ("app.json", "run.py")
CODE_DIRS = ("app",)


def app_dir(workspace: Path, slug: str) -> Path:
    return Path(workspace) / "apps" / slug


def draft_dir(workspace: Path, slug: str) -> Path:
    return Path(workspace) / "apps" / DRAFTS_DIRNAME / slug


def _check_slug(slug: str) -> None:
    if not slug or not SLUG_RE.match(slug) or len(slug) > 32:
        raise ValueError(f"invalid app slug {slug!r}")


@dataclass
class Draft:
    slug: str
    dir: Path
    app: LoadedApp


def load_draft(workspace: Path, slug: str) -> Draft | None:
    d = draft_dir(workspace, slug)
    if not (d / "app.json").is_file():
        return None
    # Severa: la bozza e' cio' che Jenny sta scrivendo, e una correzione
    # silenziosa qui diventa un errore misterioso quando il lettore gira.
    return Draft(slug=slug, dir=d, app=load_app(d, strict=True))


def list_drafts(workspace: Path) -> list[str]:
    root = Path(workspace) / "apps" / DRAFTS_DIRNAME
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and SLUG_RE.match(p.name))


def _staged(dst: Path, suffix: str) -> Path:
    """Il fratello nascosto di un'app: ``.timer.new`` / ``.timer.old``.

    Col punto davanti, perché ``scan_apps`` salta le cartelle che cominciano
    con un punto: una versione a metà non è un'app e non deve comparire.
    """
    return dst.with_name("." + dst.name + suffix)


def repair_interrupted_promotions(workspace: Path) -> list[str]:
    """Rimette a posto un'app rimasta in mezzo ai due scambi.

    Fra ``os.replace(dst, backup)`` e ``os.replace(staging, dst)`` ci sono
    microsecondi: se il processo muore lì, l'app non c'è più e la sua versione
    buona è in ``.<slug>.old``. Si rimette quella invece di lasciare l'app
    sparita fino alla prossima pubblicazione. Non solleva mai: la chiama la
    scansione delle app, che non deve poter fallire per una cartella strana.
    """
    apps_root = Path(workspace) / "apps"
    try:
        entries = list(apps_root.iterdir())
    except OSError:
        return []
    repaired: list[str] = []
    for entry in entries:
        name = entry.name
        if not (name.startswith(".") and name.endswith(".old")):
            continue
        slug = name[1:-len(".old")]
        live = app_dir(workspace, slug)
        if live.exists():
            continue
        try:
            os.replace(entry, live)
        except OSError:
            continue
        repaired.append(slug)
    return repaired


def promote_draft(workspace: Path, slug: str) -> Path:
    """La bozza diventa l'app. Il codice si sostituisce; i dati restano.

    Un'app nuova prende tutta la cartella della bozza, dati compresi (la prima
    lettura vera). Una che c'era tiene i suoi ``data/``: una correzione non
    deve cancellare quel che hai scritto.

    **Prima si compone, poi si scambia.** Fino all'08/12/2026 i file si
    scrivevano dentro l'app viva uno per uno, ``app.json`` per primo: un
    processo ucciso a metà lasciava l'app col manifest nuovo e la schermata
    vecchia, o mezza. Qui la versione nuova si costruisce accanto
    (``.<slug>.new``) e prende il posto della vecchia con due ``os.replace``:
    resta una finestra di microsecondi in cui la cartella non c'è — e
    :func:`repair_interrupted_promotions` la ricuce al primo sguardo — ma non
    esiste un istante in cui l'albero è misto.
    """
    _check_slug(slug)
    src = draft_dir(workspace, slug)
    if not (src / "app.json").is_file():
        raise FileNotFoundError(f"no draft for '{slug}'")
    dst = app_dir(workspace, slug)
    staging = _staged(dst, ".new")
    backup = _staged(dst, ".old")
    # Un processo morto fra i due scambi lascia la vecchia in `.old`: si
    # rimetta prima di decidere se l'app esiste.
    if not dst.exists() and backup.exists():
        os.replace(backup, dst)
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src, dst)
        return dst
    for leftover in (staging, backup):
        if leftover.exists():
            shutil.rmtree(leftover)
    try:
        staging.mkdir(parents=True)
        # Tutto ciò che non è codice si porta dietro: i dati dell'app sono
        # suoi, e una correzione non li tocca.
        for entry in dst.iterdir():
            if entry.name in (*CODE_FILES, "AGENT.md", *CODE_DIRS):
                continue
            _copy_any(entry, staging / entry.name)
        # Il codice nuovo. **`app.json` per ultimo**: è il file che dice che
        # questa è la versione nuova, e finché non c'è il resto non conta.
        for name in ("run.py", "AGENT.md"):
            if (src / name).is_file():
                (staging / name).write_bytes((src / name).read_bytes())
        for sub in CODE_DIRS:
            if (src / sub).is_dir():
                _copy_dir(src / sub, staging / sub)
        (staging / "app.json").write_bytes((src / "app.json").read_bytes())
        os.replace(dst, backup)
        try:
            os.replace(staging, dst)
        except OSError:
            # La vecchia torna al suo posto: meglio la versione di prima che
            # nessuna versione.
            os.replace(backup, dst)
            raise
        shutil.rmtree(backup)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    shutil.rmtree(src)
    return dst


def _copy_any(src: Path, dst: Path) -> None:
    """Copia un file o una cartella, senza ``copystat`` (v. :func:`_copy_dir`)."""
    if src.is_symlink():
        return
    if src.is_dir():
        _copy_dir(src, dst)
    else:
        dst.write_bytes(src.read_bytes())


def _copy_dir(src: Path, dst: Path) -> None:
    """Copia una cartella: solo il contenuto dei file.

    Niente ``copytree``, nemmeno con un ``copy_function`` suo: alla fine chiama
    comunque ``copystat`` sulla cartella, che copia anche gli xattr, e su
    Android ``security.selinux`` non si riscrive da un'app (EACCES). Il
    06/10/2026 sul Titan ogni ``edit`` di un'app con ``app/`` finiva così: i
    file erano già al loro posto, ma il tool rispondeva «Permission denied» e
    Jenny diceva che la correzione non era passata. I link non si seguono: una
    bozza li ha solo se qualcuno ce li ha messi da fuori.
    """
    dst.mkdir()
    for entry in src.iterdir():
        if entry.is_symlink():
            continue
        if entry.is_dir():
            _copy_dir(entry, dst / entry.name)
        elif entry.is_file():
            (dst / entry.name).write_bytes(entry.read_bytes())
