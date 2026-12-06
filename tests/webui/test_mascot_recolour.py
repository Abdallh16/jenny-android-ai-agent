"""La mascotte di Kira e' quella di Jenny, con i capelli di un altro colore.

L'utente e' stato esplicito (68362208): niente viso incollato, niente corpi
ridisegnati, niente pose cambiate. Solo la tinta dei capelli. Questo test tiene
ferme le due cose che possono rompersi in silenzio:

* la ricolorazione tocca **solo** i capelli — pelle, vestito e trasparenza
  restano pixel per pixel quelli di prima;
* i sorgenti restano **diversi fra loro**. La versione del 68044151 riscriveva
  tutti i sorgenti con lo stesso canvas e nell'APK uscivano ventitre' webp
  identici: la figura era sparita e nessuno se n'era accorto.

Gira su un canvas minuscolo, non sui 3000x3000 veri: il controllo sui sorgenti
veri lo fa ``scripts/kira_mascot.py`` a ogni build, dove il tempo non e' quello
di un test.
"""

from __future__ import annotations

import colorsys
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("PIL", reason="Pillow non è una dipendenza del progetto")

from PIL import Image  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "kira_mascot.py"


def _module():
    spec = importlib.util.spec_from_file_location("kira_mascot", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _canvas() -> Image.Image:
    """Capelli rosa, pelle, un bottone scuro e trasparenza, in una griglia 4x1."""
    image = Image.new("RGBA", (40, 10), (0, 0, 0, 0))
    pink = (222, 132, 190, 255)  # hue ~320, i capelli di Jenny
    skin = (246, 214, 198, 255)  # hue ~20, la pelle: non si tocca
    hoodie = (40, 40, 52, 255)  # quasi nero: saturazione bassa, non si tocca
    for y in range(10):
        for x in range(0, 10):
            image.putpixel((x, y), pink)
        for x in range(10, 20):
            image.putpixel((x, y), skin)
        for x in range(20, 30):
            image.putpixel((x, y), hoodie)
    return image


def _hue(pixel: tuple[int, int, int, int]) -> float:
    r, g, b, _ = pixel
    return colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)[0] * 360


def test_only_the_hair_changes() -> None:
    mascot = _module()
    before = _canvas()
    after = mascot.recolour(before)
    # Capelli: tinta verso il lilla, che e' il punto di tutto.
    hue_before, hue_after = _hue(before.getpixel((5, 5))), _hue(after.getpixel((5, 5)))
    assert abs(hue_after - 265) < 15, (hue_before, hue_after)
    # Pelle e vestito: identici, pixel per pixel.
    for x, y in ((15, 5), (25, 5), (35, 5), (39, 9)):
        assert after.getpixel((x, y)) == before.getpixel((x, y))
    # La trasparenza resta trasparenza.
    assert after.getpixel((39, 9))[3] == 0


def test_the_mask_is_the_hair_and_nothing_else() -> None:
    mascot = _module()
    mask = mascot.hair_mask(_canvas())
    assert mask.getpixel((5, 5)) == 255
    assert mask.getpixel((15, 5)) == 0
    assert mask.getpixel((25, 5)) == 0
    assert mask.getpixel((39, 9)) == 0


def test_two_different_sprites_stay_different() -> None:
    """Il guasto del 68044151: tutti i sorgenti uguali, la figura sparisce."""
    mascot = _module()
    first = _canvas()
    second = _canvas()
    second.putpixel((15, 5), (10, 120, 240, 255))
    assert mascot.recolour(first).tobytes() != mascot.recolour(second).tobytes()


def test_verify_refuses_a_change_outside_the_hair() -> None:
    mascot = _module()
    before = _canvas()
    after = mascot.recolour(before)
    after.putpixel((25, 5), (255, 255, 255, 255))  # un pixel di vestito toccato
    with pytest.raises(SystemExit):
        mascot.verify(before, after, "prova.PNG")
