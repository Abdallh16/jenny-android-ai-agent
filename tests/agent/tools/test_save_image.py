"""``save_image``: elenca le immagini della pagina, o ne salva una vera.

Il difetto che ha fatto nascere il tool (08/12/2026): chi chiedeva «salvami
questa foto» non aveva un indirizzo da dare, il modello inventava — un SVG
scritto a mano, o l'HTML della pagina sotto un nome `.jpg`. Qui si misura che
l'elenco viene dalla pagina aperta, che il salvataggio passa dallo scaricatore
(quindi registro, cartella visibile, estensione dai byte) e che una pagina al
posto di un'immagine si rifiuta.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from jenny.agent.tools import browser as browser_mod
from jenny.agent.tools.download import DownloadFileTool
from jenny.agent.tools.image_save import SaveImageTool

PAGE = "https://example.test/gallery"
LISTING = {
    "url": PAGE,
    "images": [
        {"n": 1, "url": "https://cdn.example.test/big.jpg", "w": 1600, "h": 900, "alt": "شاطئ"},
        {"n": 2, "url": "https://cdn.example.test/small.jpg", "w": 120, "h": 80, "alt": ""},
    ],
}


def _cfg() -> SimpleNamespace:
    browser = SimpleNamespace(timeout=30, engine="v2", idle_close_s=0, max_sessions=3)
    return SimpleNamespace(browser=browser)


@pytest.fixture
def page(monkeypatch):
    async def fake_call(context, method, *args, **kwargs):
        assert method == "images"
        return LISTING

    monkeypatch.setattr(browser_mod, "_call", fake_call)
    # Una pagina **aperta**: senza questa riga il tool risponde «no page is open»
    # prima ancora di chiamare il ponte (v. `test_a_page_that_is_not_open_...`).
    monkeypatch.setattr(
        browser_mod._state(browser_mod.MAIN_OWNER), "instance", object(), raising=False,
    )
    return LISTING


@pytest.fixture
def saved(monkeypatch):
    """Lo scaricatore vero, ma senza rete: registra com'è stato chiamato."""
    calls: list[dict] = []

    async def fake_execute(self, url, filename=None, app=None, referer="", **kwargs):
        calls.append({"url": url, "filename": filename, "app": app, "referer": referer})
        return f"Saved downloads/{filename}.jpg (2048 bytes, image/jpeg). Attach it."

    monkeypatch.setattr(DownloadFileTool, "execute", fake_execute)
    return calls


async def test_it_lists_the_images_of_the_open_page(tmp_path: Path, page) -> None:
    out = await SaveImageTool(tmp_path, object(), _cfg()).execute()
    assert "2 image(s)" in out
    assert "1600×900" in out and "شاطئ" in out
    assert "https://cdn.example.test/big.jpg" in out
    assert "save_image(ref=" in out


async def test_it_saves_the_one_you_pick_through_the_downloader(tmp_path: Path, page, saved) -> None:
    out = await SaveImageTool(tmp_path, object(), _cfg()).execute(ref="1")
    assert out.startswith("Saved downloads/")
    assert saved[0]["url"] == "https://cdn.example.test/big.jpg"
    # Il Referer e' la pagina: senza, mezzo web risponde con un segnaposto.
    assert saved[0]["referer"] == PAGE
    # Nome leggibile (l'alt) piu' data e ora, e **senza** estensione: la mette
    # lo scaricatore da quel che i byte sono davvero.
    assert saved[0]["filename"].startswith("شاطئ-")
    assert "." not in saved[0]["filename"]


async def test_a_number_that_is_not_there_says_so(tmp_path: Path, page) -> None:
    out = await SaveImageTool(tmp_path, object(), _cfg()).execute(ref="7")
    assert out.startswith("Error:") and "2" in out


async def test_a_page_instead_of_an_image_is_refused(tmp_path: Path, page, monkeypatch) -> None:
    async def fake_execute(self, url, filename=None, app=None, referer="", **kwargs):
        return "Saved downloads/x (1200 bytes, text/html). Attach it."

    monkeypatch.setattr(DownloadFileTool, "execute", fake_execute)
    out = await SaveImageTool(tmp_path, object(), _cfg()).execute(ref="1")
    assert out.startswith("Error:") and "not an image" in out


async def test_without_a_page_it_says_what_to_do(tmp_path: Path) -> None:
    out = await SaveImageTool(tmp_path, None, _cfg()).execute()
    assert out.startswith("Error:") and "url" in out


async def test_in_a_readonly_turn_it_refuses(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("jenny.agent.tools.image_save.current_turn_is_readonly", lambda: True)
    out = await SaveImageTool(tmp_path, object(), _cfg()).execute(url="https://x.test/a.png")
    from jenny.security.workspace_access import READONLY_TOOL_REFUSAL

    assert out == READONLY_TOOL_REFUSAL


async def test_a_page_that_is_not_open_says_what_to_do(tmp_path: Path) -> None:
    """Senza pagina aperta la frase nomina il passo che manca.

    Prima questa strada costruiva una WebView vuota, `images()` leggeva
    `about:blank` e rispondeva «nessuna immagine su questa pagina»: il modello
    ne concludeva che le immagini dal web non si possono prendere, ed e' cosi'
    che l'08/12/2026 ha rifiutato una richiesta che il tool sapeva fare.
    """
    tool = SaveImageTool(workspace=tmp_path)
    tool._android = object()   # c'e' un telefono...
    tool._owner = browser_mod.MAIN_OWNER
    tool._cfg = _cfg()
    out = await tool.execute()
    assert "no page is open" in out
    assert "browser_open" in out
    assert "url" in out
