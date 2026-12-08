"""Un'immagine che vive in un `blob:` arriva lo stesso sul telefono.

Il caso (08/12/2026): Gemini genera l'immagine e la tiene in un `blob:` dentro
la pagina. Un `blob:` non e' un file su un server — esiste solo dentro la
pagina che l'ha creato — e scaricarlo da fuori fallisce per progetto: la pagina
aveva generato l'immagine e sul telefono non arrivava niente.

Qui si fissa la strada che funziona: i byte si leggono **nella pagina**, si
portano fuori e si salvano per la stessa porta di tutti gli altri file.
"""

from __future__ import annotations

import base64
from pathlib import Path
from types import SimpleNamespace

import pytest

from jenny.agent.tools import browser as browser_mod
from jenny.agent.tools.image_save import SaveImageTool

# Un PNG vero (intestazione + un blocco): basta perche' il tipo lo dicono i byte.
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _tool(tmp_path: Path) -> SaveImageTool:
    cfg = SimpleNamespace(browser=SimpleNamespace(timeout=5, idle_close_s=0, max_sessions=3))
    return SaveImageTool(tmp_path, android_context=object(), cfg=cfg, owner="main")


@pytest.fixture()
def _page_with_a_blob(monkeypatch: pytest.MonkeyPatch):
    """Una pagina aperta, e il ponte che risponde con i byte dell'immagine."""
    monkeypatch.setattr(browser_mod, "_state", lambda owner: SimpleNamespace(instance=object()))

    async def fake_call(android, method, *args, **kwargs):
        assert method == "blobBase64", "i byte si leggono dentro la pagina"
        return {"mime": "image/png", "size": len(PNG), "data": base64.b64encode(PNG).decode()}

    monkeypatch.setattr(browser_mod, "_call", fake_call)


def test_a_blob_image_is_saved_with_the_real_bytes(tmp_path: Path, _page_with_a_blob) -> None:
    out = __import__("asyncio").run(_tool(tmp_path)._save_page_blob("blob:https://x/1", "gemini"))
    assert "Error" not in out, out
    saved = list((tmp_path / "downloads").glob("gemini*"))
    assert saved, out
    assert saved[0].suffix == ".png", "l'estensione la dicono i byte"
    assert saved[0].read_bytes() == PNG


def test_without_the_page_it_says_what_to_do(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(browser_mod, "_state", lambda owner: SimpleNamespace(instance=None))
    out = __import__("asyncio").run(_tool(tmp_path)._save_page_blob("blob:https://x/1", "gemini"))
    assert out.startswith("Error:")
    assert "browser_open" in out, "deve dire il passo che manca"


def test_an_empty_blob_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(browser_mod, "_state", lambda owner: SimpleNamespace(instance=object()))

    async def fake_call(android, method, *args, **kwargs):
        return {"mime": "image/png", "size": 0, "data": ""}

    monkeypatch.setattr(browser_mod, "_call", fake_call)
    out = __import__("asyncio").run(_tool(tmp_path)._save_page_blob("blob:https://x/1", "gemini"))
    assert out.startswith("Error:")
    assert not list((tmp_path / "downloads").glob("gemini*")) if (tmp_path / "downloads").exists() else True


def test_a_picture_behind_an_overlay_is_read_out_of_the_page(tmp_path: Path, monkeypatch) -> None:
    """Il pulsante coperto non e' un muro: l'immagine si legge dalla pagina.

    Gemini mette il suo «scarica» sotto un velo: un dito non lo prende, e una
    WebView non e' un dito (detto l'08/12/2026, kira12). Qui non si preme
    niente — si prende l'immagine piu' grande della pagina e se ne leggono i
    byte da dentro (v. `grabPageImage`).
    """
    monkeypatch.setattr(browser_mod, "_state", lambda owner: SimpleNamespace(instance=object()))

    async def fake_call(android, method, *args, **kwargs):
        assert method == "grabPageImage", "l'immagine si legge dalla pagina, non da un indirizzo"
        return {"mime": "image/png", "w": 1024, "h": 1024, "kind": "canvas",
                "data": base64.b64encode(PNG).decode()}

    monkeypatch.setattr(browser_mod, "_call", fake_call)

    out = __import__("asyncio").run(_tool(tmp_path).execute(page=True, filename="gemini"))
    assert "downloads/" in out, out
    written = list((tmp_path / "downloads").iterdir())
    assert len(written) == 1
    assert written[0].read_bytes() == PNG
