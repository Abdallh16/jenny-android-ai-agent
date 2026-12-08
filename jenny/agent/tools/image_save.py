"""Salvare un'immagine: la famiglia delle immagini.

Perche' esiste, in una riga: l'unico scaricatore che c'era (``download_file``)
prende un indirizzo e basta, e non sa niente della pagina aperta. Chi chiede
«salvami questa foto» non ha un indirizzo da dare — la pagina ce l'ha, e su una
pagina con ``srcset`` l'indirizzo normale e' la **miniatura**. Da li' il modello
inventava: un SVG scritto a mano, o l'HTML della pagina salvato sotto un nome
``.jpg`` (detto dall'utente l'08/12/2026).

Questa e' l'altra meta' del mestiere:

- senza argomenti **elenca** le immagini della pagina aperta (numero, misura
  vera, alt, e l'indirizzo della variante piu' grande);
- con ``ref`` (il numero) o ``url`` **salva** quella, con i byte veri e
  l'estensione che i byte dicono.

Il salvataggio non e' riscritto qui: passa da ``download_file``, quindi il
registro del turno, la copia in Download/Kira, il rifiuto in sola lettura e il
controllo «mi hai mandato una pagina, non un'immagine» sono gli stessi. Due
strade per scrivere un file sono due modi di sbagliare.
"""

from __future__ import annotations

import base64
import json
import re
import time
from pathlib import Path
from typing import Any

from jenny.agent.tools.base import Tool, tool_parameters
from jenny.agent.tools.result import is_error_text
from jenny.agent.tools.schema import BooleanSchema, StringSchema, tool_parameters_schema
from jenny.security.workspace_access import READONLY_TOOL_REFUSAL, current_turn_is_readonly


def _slug(text: str, fallback: str = "image") -> str:
    """Un nome leggibile: le parole dell'alt, non un hash."""
    cleaned = re.sub(r"[^0-9A-Za-z\u0600-\u06FF]+", "-", (text or "").strip()).strip("-")
    return (cleaned[:40] or fallback).lower()


def _ext_for(mime: str, data: bytes) -> str:
    """L'estensione la dicono i byte, non l'URL (che qui e' un `blob:`)."""
    from jenny.utils.helpers import detect_image_mime

    guessed = detect_image_mime(data) or mime
    return {
        "image/png": ".png",
        "image/jpeg": ".jpg",
        "image/webp": ".webp",
        "image/gif": ".gif",
        "image/avif": ".avif",
    }.get(guessed, ".png")


def _readable_name(alt: str, url: str) -> str:
    """``alt`` (o il nome del file remoto) piu' la data e l'ora.

    Senza estensione di proposito: la mette ``download_file`` da quel che i byte
    sono davvero, che e' l'unico modo di non chiamare ``.jpg`` un PNG.
    """
    stem = _slug(alt or Path(url.split("?")[0]).stem)
    return f"{stem}-{time.strftime('%Y-%m-%d-%H%M')}"


def _probe_image(data: bytes) -> str | None:
    """Che immagine e', e quanto e' grande, letto **dai byte**.

    Non basta che i byte non siano vuoti: un file da 900 byte che si chiama
    ``.png`` e' un errore di pagina, non una foto. Qui si guarda l'intestazione
    e si dice «PNG 1024x1024» solo quando e' vero.
    """
    from jenny.utils.helpers import detect_image_mime

    mime = detect_image_mime(data)
    if not mime:
        return None
    size = ""
    try:
        if mime == "image/png" and len(data) >= 24:
            width = int.from_bytes(data[16:20], "big")
            height = int.from_bytes(data[20:24], "big")
            size = f" {width}x{height}"
        elif mime == "image/gif" and len(data) >= 10:
            width = int.from_bytes(data[6:8], "little")
            height = int.from_bytes(data[8:10], "little")
            size = f" {width}x{height}"
        elif mime == "image/jpeg":
            index = 2
            while index + 9 < len(data):
                if data[index] != 0xFF:
                    index += 1
                    continue
                marker = data[index + 1]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB):
                    height = int.from_bytes(data[index + 5:index + 7], "big")
                    width = int.from_bytes(data[index + 7:index + 9], "big")
                    size = f" {width}x{height}"
                    break
                index += 2 + int.from_bytes(data[index + 2:index + 4], "big")
    except (IndexError, ValueError):
        size = ""
    return f"{mime}{size}"


@tool_parameters(
    tool_parameters_schema(
        url=StringSchema("The image's own address. Omit it (and ref) to list the page's images."),
        ref=StringSchema("The number of an image from the list (1, 2, …). Saves that one."),
        filename=StringSchema("Optional name for the saved file, without extension."),
        app=StringSchema("Optional: a Kira App's slug, to save it in that app's photos."),
        page=BooleanSchema(description=(
            "Read the biggest image or canvas straight out of the open page, no clicking. Use it "
            "when the download button cannot be pressed or the picture has no address."
        )),
    )
)
class SaveImageTool(Tool):
    """Elenca le immagini della pagina, o ne salva una con i byte veri."""

    _scopes = {"core", "orchestrator", "subagent"}

    name = "save_image"
    description = (
        "Save an image from the page open in Kira's browser as the real file. It lands in "
        "downloads/ in your workspace, and is copied from there into the phone's Pictures/Kira "
        "gallery folder — the copy is best effort, so the file you have is the one in downloads/. "
        "No arguments lists the page's images (number, real size, alt, largest variant); then "
        "call it again with `ref`. Already have the image's own address? Pass `url`. A web page "
        "is refused: HTML back means the address was the page. A download button you cannot "
        "press is not a dead end: pass `page=true`."
    )

    def __init__(self, workspace: str | Path, android_context: Any = None,
                 cfg: Any = None, owner: str = "main") -> None:
        self._workspace = workspace
        self._android = android_context
        self._cfg = cfg
        self._owner = owner

    @classmethod
    def create(cls, ctx: Any) -> Tool:
        from jenny.agent.tools.browser import owner_for

        return cls(
            ctx.workspace,
            getattr(ctx, "android_context", None),
            getattr(getattr(ctx, "config", None), "android_web", None),
            owner_for(ctx),
        )

    @classmethod
    def enabled(cls, ctx: Any) -> bool:
        return True

    async def _save_page_blob(self, address: str, name: str) -> str:
        """I byte di un `blob:` della pagina aperta, salvati come un'immagine."""
        return await self._save_from_page("blobBase64", (address,), name, source=address)

    async def _save_page_image(self, name: str) -> str:
        """L'immagine piu' grande della pagina, letta **da dentro** la pagina.

        E' la strada che non ha bisogno del pulsante «scarica»: il pulsante di
        Gemini sta sotto un velo, e un velo si tocca solo con un dito che non
        c'e'. Si guarda la pagina, si prende l'immagine piu' grande (`img` o
        `canvas`) e se ne leggono i byte li' dentro (v. ``grabPageImage``).
        """
        return await self._save_from_page("grabPageImage", (), name, source="the open page")

    async def _save_from_page(self, method: str, extra: tuple[Any, ...], name: str,
                              source: str = "") -> str:
        """I byte di qualcosa che vive nella pagina aperta, salvati come immagine.

        Non si fida di aver *chiesto* i byte: li controlla. Dopo il salvataggio
        il file deve esistere, non essere vuoto e avere un'intestazione da
        immagine; se una di queste tre cose manca, l'errore dice quale. Ed e'
        il motivo per cui tre giri di lavoro sembravano giusti e non
        funzionavano: nessuno guardava il file.
        """
        from jenny.agent.tools.browser import _call, _state

        if self._android is None or _state(self._owner).instance is None:
            return (
                "Error: that image exists only inside the page, and no page is open in "
                "Kira's browser any more. Call `browser_open` on the page and try again."
            )
        browser_cfg = getattr(self._cfg, "browser", None)
        timeout = int(getattr(browser_cfg, "timeout", 30) or 30)
        try:
            out = await _call(
                self._android, method, *extra, timeout,
                timeout=timeout,
                idle_s=int(getattr(browser_cfg, "idle_close_s", 0) or 0),
                owner=self._owner,
                max_sessions=int(getattr(browser_cfg, "max_sessions", 3) or 3),
            )
        except Exception as exc:  # noqa: BLE001 - il ponte puo' mancare o cadere
            return f"Error: could not read the image from the page: {exc}"
        if isinstance(out, str):
            try:
                out = json.loads(out)
            except ValueError:
                return (
                    "Error: the browser bridge answered with something that is not an "
                    f"answer about an image: {out[:200]}"
                )
        if not isinstance(out, dict):
            return "Error: the browser bridge answered with something that is not an image."
        data = b""
        if not out.get("error"):
            try:
                data = base64.b64decode(str(out.get("data") or ""), validate=False)
            except Exception:  # noqa: BLE001 - base64 rotto = nessun file
                return "Error: the page returned an image whose bytes I could not decode."
        if not data:
            # La pagina non ha voluto i byte (o non li ha). Se ci ha lasciato
            # l'indirizzo, si prova **un'altra** strada: prenderlo da fuori. Non
            # e' un ritentativo dello stesso tentativo.
            address = str(out.get("url") or "")
            why = str(out.get("error") or "the page returned an empty image")
            if address:
                by_address = await self._save_by_address(address, name)
                if not is_error_text(by_address):
                    return by_address + f" (the page itself would not hand over the bytes: {why})"
                return f"Error: {why}. Taking its address from outside failed too: {by_address}"
            return f"Error: {why}"
        probe = _probe_image(data)
        if probe is None:
            return (
                f"Error: what the page handed over is not a decodable image "
                f"({len(data)} bytes, no image header). Not saved."
            )
        from jenny.agent.tools.download import DownloadFileTool

        if not Path(name).suffix:
            name = name + _ext_for(str(out.get("mime") or ""), data)
        saved = await DownloadFileTool(workspace=self._workspace).save_bytes(name, data, source)
        return self._verified(saved, probe)

    async def _save_by_address(self, address: str, name: str) -> str:
        """La stessa immagine presa dall'indirizzo, quando la pagina non cede i byte."""
        from jenny.agent.tools.download import DownloadFileTool

        if Path(name).suffix:
            name = str(Path(name).with_suffix(""))
        return await DownloadFileTool(workspace=self._workspace).execute(url=address, filename=name)

    def _verified(self, saved: str, probe: str) -> str:
        """Il file c'e' davvero? Questa e' la riga che mancava da tre giri."""
        if is_error_text(saved):
            return saved
        match = re.search(r"Saved (\S+)", saved)
        if not match:
            return saved
        rel = match.group(1)
        from jenny.agent.tools.download import DownloadFileTool

        path = DownloadFileTool(workspace=self._workspace).saved_file(rel)
        try:
            size = path.stat().st_size
        except OSError as exc:
            return f"Error: storage refused the image: it is not at {rel} ({exc})"
        if size <= 0:
            return f"Error: the file at {rel} is empty."
        note = ""
        from jenny.runtime.visible_files import get_android_context

        if get_android_context() is None:
            note = " The phone's gallery copy did not run (no phone here)."
        return saved + f" Checked on disk: {rel} exists, {size} bytes, header says {probe}.{note}"

    async def _page_images(self) -> dict[str, Any] | str:
        """Le immagini della pagina aperta, o la frase che dice perche' no."""
        from jenny.agent.tools.browser import _call, _state

        # **La pagina, prima del ponte.** Senza questa riga `_call` costruisce
        # una WebView nuova e vuota (`browser.py::_get_browser`), `images()`
        # legge `document.images` di `about:blank` e torna `[]`: il modello
        # riceveva «nessuna immagine su questa pagina» e concludeva che le sue
        # immagini dal web non si possono prendere (detto l'08/12/2026, ed e'
        # esattamente la frase con cui ha rifiutato). La frase qui sotto invece
        # nomina il passo che manca.
        no_page = (
            "Error: no page is open in Kira's browser. Call `browser_open` on the page "
            "first, or pass the image's own address with `url`."
        )
        if self._android is None:
            return no_page
        if _state(self._owner).instance is None:
            return no_page
        browser_cfg = getattr(self._cfg, "browser", None)
        timeout = int(getattr(browser_cfg, "timeout", 30) or 30)
        engine = str(getattr(browser_cfg, "engine", "v2") or "v2")
        try:
            out = await _call(
                self._android, "images", timeout, engine,
                timeout=timeout,
                idle_s=int(getattr(browser_cfg, "idle_close_s", 0) or 0),
                owner=self._owner,
                max_sessions=int(getattr(browser_cfg, "max_sessions", 3) or 3),
            )
        except Exception as exc:  # noqa: BLE001 - il ponte puo' mancare o cadere
            return f"Error: could not read the page: {exc}"
        if isinstance(out, str):
            return out
        if not isinstance(out, dict):
            return "Error: could not read the page."
        if out.get("error"):
            return f"Error: {out['error']}"
        return out

    async def execute(self, url: str = "", ref: str = "", filename: str = "",
                      app: str = "", page: bool = False, **kwargs: Any) -> str:
        if current_turn_is_readonly():
            return READONLY_TOOL_REFUSAL
        address = str(url or "").strip(" \t\r\n`\"'")
        page_url = ""
        if not address and page:
            wanted = str(filename or "").strip() or "page-image"
            return await self._save_page_image(wanted)

        if not address:
            listing = await self._page_images()
            if isinstance(listing, str):
                return listing
            items = listing.get("images") or []
            page_url = str(listing.get("url") or "")
            if not str(ref or "").strip():
                return self._render(items, page_url)
            try:
                number = int(str(ref).strip())
            except ValueError:
                return "Error: ref is the number of an image in the list (1, 2, …)."
            if not 1 <= number <= len(items):
                return (
                    f"Error: there is no image {number} on this page: it lists {len(items)}."
                )
            address = str(items[number - 1].get("url") or "")
            if not address:
                return "Error: that image has no address I can fetch."
            alt = str(items[number - 1].get("alt") or "")
        else:
            alt = ""

        from jenny.agent.tools.download import DownloadFileTool

        name = str(filename or "").strip() or _readable_name(alt, address)
        if address.startswith("blob:"):
            # Un `blob:` non e' un file su un server: vive dentro la pagina che
            # l'ha creato (Gemini tiene cosi' l'immagine generata) e scaricarlo
            # da fuori fallisce per progetto. I byte si leggono **nella
            # pagina** e si salvano per la stessa strada di tutti gli altri.
            return await self._save_page_blob(address, name)
        if Path(name).suffix:
            # Un'estensione scritta a mano e' un'ipotesi: la toglie, perche' la
            # vera la dicono i byte.
            name = str(Path(name).with_suffix(""))
        out = await DownloadFileTool(workspace=self._workspace).execute(
            url=address, filename=name, app=str(app or "").strip() or None, referer=page_url,
        )
        if is_error_text(out):
            return out
        if "image/" not in out:
            # Non e' un'immagine: il file non resta come se lo fosse.
            return (
                "Error: that address is not an image. "
                + out.split("Saved ", 1)[-1].split("). ", 1)[-1]
            )
        return out

    def _render(self, items: list[dict[str, Any]], page: str) -> str:
        if not items:
            return (
                "No images on this page that a person would see. If you expected one, the page "
                "may still be loading, or the picture is drawn by the page (a canvas) and has no "
                "address to fetch: call `save_image(page=true)` and it is read straight out of "
                "the page."
            )
        lines = [f"{len(items)} image(s) on {page or 'the open page'}:"]
        for item in items:
            size = f"{item.get('w', 0)}×{item.get('h', 0)}"
            alt = str(item.get("alt") or "").strip()
            lines.append(
                f"{item.get('n')}. {size}" + (f" — {alt}" if alt else "") + f"\n   {item.get('url')}"
            )
        lines.append("Save one with save_image(ref=<number>).")
        return "\n".join(lines)


TOOLS = [SaveImageTool]
