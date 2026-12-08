"""Tool per scaricare file dal web nella cartella ``downloads/`` del workspace.

A differenza di ``web_fetch`` (che estrae testo leggibile da una pagina),
``download_file`` salva il payload binario così com'è: immagini, PDF, archivi,
qualsiasi file. La destinazione è sempre ``downloads/`` — mai la root — e il
file può poi essere presentato in chat come allegato (``message`` con ``media``)
o, per le immagini, embed markdown inline.

**``downloads/`` di chi.** Della radice del *turno*, non dell'installazione:
dentro un progetto è ``<progetto>/downloads/``. Fino al 22/08 era sempre quella
dell'installazione, ed era una scrittura fuori dal progetto che il confine non
vedeva passare — la destinazione non passa da ``resolve_allowed_path``, quindi il
cancello non aveva niente da guardare. Il prompt di un progetto dice «scrivi solo
dentro questa cartella», e questo lo rendeva falso.

Robustezza (stesso pattern di ``webui/media_ingest``): validazione SSRF
pre-fetch e su ogni hop di redirect, cap di dimensione in streaming, nome file
sanificato (parametro esplicito > Content-Disposition > basename dell'URL),
scrittura atomica. Modulo fidato di prima parte: importa ``httpx``
direttamente come i provider.
"""

from __future__ import annotations

import mimetypes
import re
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import httpx
from loguru import logger

from jenny.agent.tools.base import Tool, tool_parameters
from jenny.agent.tools.schema import StringSchema, tool_parameters_schema
from jenny.runtime import visible_files
from jenny.security.fetch import BROWSER_USER_AGENT, open_validated_stream, read_capped
from jenny.security.network import validate_url_target
from jenny.security.subagent_policy import journal_touch
from jenny.security.workspace_access import (
    READONLY_TOOL_REFUSAL,
    current_turn_is_readonly,
    current_write_root,
)
from jenny.utils.helpers import detect_image_mime, ensure_dir, safe_filename
from jenny.utils.path import atomic_write, safe_expanduser

# Limiti operativi.
TIMEOUT_S = 60.0
MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024
DOWNLOADS_SUBDIR = "downloads"

_BROWSER_HEADERS = {"User-Agent": BROWSER_USER_AGENT, "Accept": "*/*"}

# filename= o filename*=UTF-8''… nel Content-Disposition (basta il caso comune).
_CONTENT_DISPOSITION_NAME_RE = re.compile(
    r"filename\*?=(?:UTF-8''|\"?)([^\";]+)\"?", re.IGNORECASE
)


#: Le estensioni che dicono «questo e' un'immagine»: se il server risponde con
#: una pagina, l'errore lo dice invece di salvare l'HTML sotto un nome .jpg.
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".heic", ".avif", ".svg"}

#: Un tipo che vuol dire «ti ho mandato la pagina, non il file».
_PAGE_TYPES = {"text/html", "application/xhtml+xml"}


def _decode_data_url(url: str) -> tuple[bytes, str] | str:
    """``data:image/png;base64,…`` → i byte veri. Una stringa = il rifiuto."""
    head, _, payload = url[5:].partition(",")
    if not payload:
        return "Error: that data: URL carries nothing"
    parts = head.split(";")
    mime = parts[0] or "application/octet-stream"
    try:
        if any(p.strip().lower() == "base64" for p in parts[1:]):
            import base64

            data = base64.b64decode(payload, validate=False)
        else:
            from urllib.parse import unquote_to_bytes

            data = unquote_to_bytes(payload)
    except Exception:
        return "Error: that data: URL is not valid base64"
    if len(data) > MAX_DOWNLOAD_BYTES:
        return f"Error: file exceeds the {MAX_DOWNLOAD_BYTES // (1024 * 1024)} MB limit"
    return data, mime


def _filename_from_disposition(header: str | None) -> str | None:
    if not header:
        return None
    m = _CONTENT_DISPOSITION_NAME_RE.search(header)
    if not m:
        return None
    name = safe_filename(unquote(m.group(1)))
    return name or None


def _filename_from_url(url: str) -> str | None:
    try:
        name = Path(unquote(urlparse(url).path)).name
    except (ValueError, OSError):
        return None
    name = safe_filename(name)
    return name or None


def _unique_path(directory: Path, name: str) -> Path:
    """Path libero in ``directory``: a collisione appende ``-1``, ``-2``, …"""
    target = directory / name
    if not target.exists():
        return target
    stem, suffix = target.stem, target.suffix
    for i in range(1, 1000):
        candidate = directory / f"{stem}-{i}{suffix}"
        if not candidate.exists():
            return candidate
    return directory / f"{stem}-{uuid.uuid4().hex[:8]}{suffix}"


async def _fetch_streaming(
    client: httpx.AsyncClient, url: str, referer: str = ""
) -> tuple[bytes, str, str | None, str]:
    """Scarica ``url`` seguendo i redirect a mano, validando ogni hop (SSRF).

    Ritorna ``(data, final_url, content_disposition)``. Solleva ``ValueError``
    con un messaggio leggibile per ogni condizione di errore.
    """
    headers = dict(_BROWSER_HEADERS)
    # Il Referer e' quello che distingue «la pagina mi ha mandato» da «qualcuno
    # chiede il file dal nulla»: senza, mezzo web risponde con un segnaposto (e
    # i segnaposto sono spesso SVG, che poi finivano salvati come se fossero
    # l'immagine). Arriva dal chiamante, che sa da che pagina viene.
    if referer:
        headers["Referer"] = referer
    async with open_validated_stream(
        client, url, validate=validate_url_target, headers=headers,
    ) as (resp, final_url):
        data = await read_capped(
            resp, MAX_DOWNLOAD_BYTES,
            f"file exceeds the {MAX_DOWNLOAD_BYTES // (1024 * 1024)} MB limit",
        )
        content_type = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
        return data, final_url, resp.headers.get("content-disposition"), content_type


@tool_parameters(
    tool_parameters_schema(
        url=StringSchema("HTTP(S) URL of the file to download"),
        filename=StringSchema(
            "Optional filename for the saved file (extension included). "
            "Defaults to the server-provided or URL-derived name."
        ),
        referer=StringSchema(
            "Optional: the page the file belongs to. Sent as the Referer header, which is what "
            "makes many hosts answer with the real file instead of a placeholder."
        ),
        app=StringSchema(
            "Optional: a Jenny App's slug. Saves the image in that app's photos instead of "
            "downloads/: an app's screen cannot load web images, so store the returned name."
        ),
        required=["url"],
    )
)
class DownloadFileTool(Tool):
    """Scarica un file qualsiasi dal web dentro ``workspace/downloads/``."""

    _scopes = {"core", "subagent"}

    name = "download_file"
    description = (
        "Download ANY file from the web (image, PDF, archive, document, …) and "
        "save it into the workspace `downloads/` folder. "
        "Use this whenever the user wants a file fetched, saved, or sent to them. "
        "Then present it in chat: attach the returned path via the `message` tool "
        "`media` parameter (any file type), or for an image embed it inline as "
        "`![description](downloads/name.jpg)`. "
        "Never fake a requested file by hand-writing SVG/code or decoding base64 "
        "blobs — download the real thing with this tool. "
        f"Max size {MAX_DOWNLOAD_BYTES // (1024 * 1024)} MB."
    )

    @classmethod
    def create(cls, ctx: Any) -> Tool:
        return cls(workspace=ctx.workspace)

    def __init__(self, workspace: str | Path, client: httpx.AsyncClient | None = None):
        self._workspace = safe_expanduser(workspace)
        # Client iniettabile per i test (httpx.MockTransport).
        self._client = client

    def _app_media_dir(self, app: str) -> Path | str:
        """La cartella delle foto dell'app *app*, o il messaggio d'errore."""
        from jenny.apps.manifest import SLUG_RE
        from jenny.apps.slip_view import MEDIA_DIR

        if SLUG_RE.match(app) is None:
            return "Error: app must be the slug of an app (lowercase, dashes)"
        app_root = self._workspace / "apps" / app
        if not (app_root / "app.json").is_file():
            return f"Error: no app called {app!r}"
        return app_root / "data" / MEDIA_DIR

    async def execute(self, url: str, filename: str | None = None, app: str | None = None,
                      referer: str = "", **kwargs: Any) -> str:
        # Prima della rete, non dopo: scaricare 20 MB per poi rifiutare la
        # scrittura sarebbe traffico buttato. La destinazione di questo tool e'
        # fissa (``<installazione>/downloads/``) e non passa da
        # ``resolve_allowed_path``, quindi il cancello non la vede: il controllo
        # va chiesto qui.
        if current_turn_is_readonly():
            return READONLY_TOOL_REFUSAL
        url = url.strip(" \t\r\n`\"'")
        media_dir: Path | None = None
        if app:
            found = self._app_media_dir(str(app).strip())
            if isinstance(found, str):
                return found
            media_dir = found
        # Una `data:` non passa dalla rete: i byte sono gia' nella stringa. Era
        # il caso che finiva con un SVG scritto a mano «perche' non c'era altro».
        decoded: tuple[bytes, str] | None = None
        if url.lower().startswith("data:"):
            parsed = _decode_data_url(url)
            if isinstance(parsed, str):
                return parsed
            decoded = parsed
        elif not url.lower().startswith(("http://", "https://")):
            return "Error: url must be http(s)"

        if decoded is not None:
            data, content_type = decoded
            final_url, disposition = "", None
        else:
            owns_client = self._client is None
            client = self._client or httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=False)
            try:
                data, final_url, disposition, content_type = await _fetch_streaming(
                    client, url, referer
                )
            except ValueError as e:
                return f"Error: download failed: {e}"
            except httpx.HTTPError as e:
                return f"Error: download failed: {e}"
            finally:
                if owns_client:
                    await client.aclose()

        if not data:
            return "Error: download failed: empty response body"

        name = (
            (safe_filename(filename) if filename else None)
            or _filename_from_disposition(disposition)
            or _filename_from_url(final_url)
            or f"download-{uuid.uuid4().hex[:8]}"
        )
        # Che cosa e' arrivato davvero. Se il server ha risposto con una pagina
        # dove si chiedeva un'immagine, il file non si salva: si dice qual e' il
        # tool giusto. Prima finiva un HTML (o un segnaposto SVG) sotto il nome
        # dell'immagine, e da li' in poi era un file rotto che sembrava buono.
        sniffed = detect_image_mime(data)
        looks_like_page = content_type in _PAGE_TYPES or data[:256].lstrip()[:15].lower().startswith(
            (b"<!doctype html", b"<html")
        )
        if looks_like_page and (app or Path(name).suffix.lower() in _IMAGE_EXTS):
            return (
                "Error: the server sent a web page, not the file. That URL is the page, not the "
                "image: use `save_image` with this page open (it lists the page's images and "
                "fetches the real bytes), or pass the image's own address."
            )
        # L'estensione la decide il contenuto, non l'URL: un .jpg che contiene un
        # PNG e' un file che nessuno apre.
        if sniffed:
            ext = mimetypes.guess_extension(sniffed) or ""
            current = Path(name).suffix.lower()
            if not current:
                name += ext
            elif current in _IMAGE_EXTS and ext and current != ext and not (
                {current, ext} <= {".jpg", ".jpeg"}
            ):
                name = str(Path(name).with_suffix(ext))

        if media_dir is not None:
            return self._save_app_media(media_dir, str(app).strip(), name, data, url)

        # ``downloads/`` sta nella radice del turno: dal passo T4.4 «dove posso
        # scrivere» ha una sola risposta, e un tool con destinazione fissa non e'
        # un'eccezione. Dentro un aiutante: il «prima» per l'annulla
        # (``agent.write_journal``); la cartella prima di crearla, il file
        # prima di scriverlo.
        downloads_dir = current_write_root(self._workspace) / DOWNLOADS_SUBDIR
        if not downloads_dir.exists():
            journal_touch(downloads_dir)
        ensure_dir(downloads_dir)
        target = _unique_path(downloads_dir, name)
        journal_touch(target)
        try:
            atomic_write(target, data)
        except OSError as e:
            return f"Error: could not save file: {e}"

        mime = (
            detect_image_mime(data)
            or mimetypes.guess_type(target.name)[0]
            or "application/octet-stream"
        )
        rel = f"{DOWNLOADS_SUBDIR}/{target.name}"
        logger.info("download_file: saved {} ({} bytes, {}) from {}", rel, len(data), mime, url)
        # Un file che finisce solo nel workspace è il file che l'utente non trova:
        # la copia nella cartella visibile è best-effort e non cambia l'esito.
        visible = await visible_files.export_quietly(target)
        return (
            f"Saved {rel} ({len(data)} bytes, {mime}). "
            + (f"{visible} " if visible else "")
            + "Attach it with the `message` tool `media` parameter to send it in chat"
            + (", or embed it inline as `![description](" + rel + ")`."
               if mime.startswith("image/") else ".")
        )


    async def save_bytes(self, name: str, data: bytes, url: str = "") -> str:
        """Salva byte che qualcuno ha **gia'** in mano.

        La coda di :meth:`execute` senza il download: serve a chi i byte li ha
        gia' — una pagina che tiene un'immagine in un `blob:` (v.
        ``save_image``), dove scaricare l'indirizzo da fuori fallisce per
        progetto. Il file finisce nello stesso posto degli altri: ``downloads/``
        nel workspace, e la copia best-effort nella cartella visibile del
        telefono.
        """
        safe = (safe_filename(name) if name else "") or f"download-{uuid.uuid4().hex[:8]}"
        downloads_dir = current_write_root(self._workspace) / DOWNLOADS_SUBDIR
        if not downloads_dir.exists():
            journal_touch(downloads_dir)
        ensure_dir(downloads_dir)
        target = _unique_path(downloads_dir, safe)
        journal_touch(target)
        try:
            atomic_write(target, data)
        except OSError as e:
            return f"Error: could not save file: {e}"
        mime = (
            detect_image_mime(data)
            or mimetypes.guess_type(target.name)[0]
            or "application/octet-stream"
        )
        rel = f"{DOWNLOADS_SUBDIR}/{target.name}"
        logger.info("save_bytes: saved {} ({} bytes, {}) from {}", rel, len(data), mime, url)
        visible = await visible_files.export_quietly(target)
        return (
            f"Saved {rel} ({len(data)} bytes, {mime}). "
            + (f"{visible} " if visible else "")
            + "Attach it with the `message` tool `media` parameter to send it in chat"
            + (", or embed it inline as `![description](" + rel + ")`."
               if mime.startswith("image/") else ".")
        )

    def saved_file(self, rel: str) -> Path:
        """Il file che :meth:`save_bytes` ha appena scritto, per chi lo controlla.

        Chi salva un'immagine deve poter **vedere** il file: esistere, non essere
        vuoto, avere l'intestazione giusta. La strada per arrivarci resta una
        sola — la radice scrivibile si chiede qui, non in ogni tool che salva.
        """
        return current_write_root(self._workspace) / rel

    def _save_app_media(self, media_dir: Path, app: str, name: str, data: bytes, url: str) -> str:
        """Una foto nelle immagini dell'app: solo immagini, con l'estensione giusta."""
        from jenny.apps.slip_view import MAX_MEDIA_BYTES, MEDIA_MIMES

        mime = detect_image_mime(data)
        if mime not in set(MEDIA_MIMES.values()):
            return "Error: not an image (jpg, png, webp or gif): an app's photos are images only"
        if len(data) > MAX_MEDIA_BYTES:
            return f"Error: image larger than {MAX_MEDIA_BYTES // (1024 * 1024)} MB"
        ext = next(e for e, m in MEDIA_MIMES.items() if m == mime)
        stem = re.sub(r"[^A-Za-z0-9._-]+", "-", Path(name).stem).strip("-.")[:80] or "photo"
        if not media_dir.exists():
            journal_touch(media_dir)
        ensure_dir(media_dir)
        target = _unique_path(media_dir, stem + ext)
        journal_touch(target)
        try:
            atomic_write(target, data)
        except OSError as e:
            return f"Error: could not save image: {e}"
        logger.info("download_file: saved {} into app {} ({} bytes) from {}", target.name, app, len(data), url)
        return (
            f"Saved {target.name} in the photos of app {app!r} ({len(data)} bytes, {mime}). "
            f"Store the name {target.name!r} where the app keeps its photos; its screen shows it "
            "with jenny.media(name)."
        )


# Registrazione esplicita dei tool di questo modulo (Fase 5.3): il
# ToolLoader legge questa lista invece della reflection dir(). Un nuovo
# tool va aggiunto qui esplicitamente.
TOOLS = [DownloadFileTool]
