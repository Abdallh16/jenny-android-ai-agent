"""Deriva le icone di Kira dall'illustrazione dell'utente.

Uso:  python3 scripts/kira_icon.py SORGENTE.jpg

L'illustrazione **non sta nel repository**: e' dell'utente e non ha una licenza.
Questo script la legge da un percorso locale e scrive solo i file derivati, che
restano fuori da git (v. `.gitignore`) e vengono rigenerati prima della
compilazione dell'APK.

Scrive, dentro `android/app/src/main/res/`:

- `mipmap-*/ic_launcher_foreground.png` — l'illustrazione intera, ingrandita
  quel tanto che i suoi angoli neri restino **fuori** dalla maschera del
  launcher (cerchio o squircle): dentro si vede il disegno, non il bordo scuro.
- `mipmap-*/ic_launcher_background.png` — il viola del bordo, per quel che
  resta scoperto.
- `mipmap-*/ic_launcher.png` e `ic_launcher_round.png` — icone legacy 48-192,
  l'illustrazione intera.
- `drawable-nodpi/kira_artwork.png` — l'illustrazione intera, per lo splash
  dentro l'app.
- `drawable-nodpi/ic_notification_large.png` — il viso, per le notifiche.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "android" / "app" / "src" / "main" / "res"

DENSITIES = {"mdpi": 1.0, "hdpi": 1.5, "xhdpi": 2.0, "xxhdpi": 3.0, "xxxhdpi": 4.0}
LEGACY = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}

# L'illustrazione e' un quadrato con gli angoli arrotondati su fondo nero: se
# resta dentro la tela adattiva cosi' com'e', la maschera circolare del launcher
# porta dentro anche quegli angoli, e l'icona sembra sporca di nero. Ingrandita
# di poco, gli angoli finiscono fuori dalla maschera e il disegno riempie la
# piastrella.
COVER = 1.10
BACKDROP = (43, 11, 74, 255)
SS = 4


def _square(art: Image.Image) -> Image.Image:
    w, h = art.size
    side = min(w, h)
    return art.crop(((w - side) // 2, (h - side) // 2, (w + side) // 2, (h + side) // 2))


def _cover(art: Image.Image, size: int, scale: float) -> Image.Image:
    big = _square(art).resize((int(size * scale), int(size * scale)), Image.LANCZOS)
    out = Image.new("RGB", (size, size), BACKDROP[:3])
    out.paste(big, ((size - big.width) // 2, (size - big.height) // 2))
    return out.convert("RGBA")


def _circle(image: Image.Image, size: int) -> Image.Image:
    canvas = size * SS
    art = image.resize((canvas, canvas), Image.LANCZOS)
    mask = Image.new("L", (canvas, canvas), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, canvas - 1, canvas - 1), fill=255)
    out = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    out.paste(art, (0, 0), mask)
    return out.resize((size, size), Image.LANCZOS)


def _round(image: Image.Image, size: int) -> Image.Image:
    """Angoli arrotondati con l'alfa: l'illustrazione e' un quadrato su fondo
    nero, e su un launcher chiaro quegli angoli si vedono come un bordo scuro.
    Tagliati via, l'icona legacy ha la stessa forma del disegno."""
    canvas = size * SS
    art = image.resize((canvas, canvas), Image.LANCZOS)
    mask = Image.new("L", (canvas, canvas), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, canvas - 1, canvas - 1), radius=int(canvas * 0.22), fill=255,
    )
    out = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    out.paste(art, (0, 0), mask)
    return out.resize((size, size), Image.LANCZOS)


def face(art: Image.Image) -> Image.Image:
    """Il viso, per la notifica: occhi, guance, sorriso e la molletta a gatto."""
    w, h = art.size
    box = (int(0.11 * w), int(0.06 * h), int(0.79 * w), int(0.74 * h))
    crop = art.crop(box)
    side = min(crop.size)
    left = (crop.width - side) // 2
    top = (crop.height - side) // 2
    return crop.crop((left, top, left + side, top + side))


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    art = Image.open(sys.argv[1]).convert("RGB")

    for density, scale in DENSITIES.items():
        folder = RES / f"mipmap-{density}"
        folder.mkdir(parents=True, exist_ok=True)
        side = int(round(108 * scale))
        _cover(art, side, COVER).save(folder / "ic_launcher_foreground.png")
        Image.new("RGBA", (side, side), BACKDROP).save(folder / "ic_launcher_background.png")
        legacy = _round(_cover(art, LEGACY[density], 1.0), LEGACY[density])
        legacy.save(folder / "ic_launcher.png")
        _circle(legacy, LEGACY[density]).save(folder / "ic_launcher_round.png")

    nodpi = RES / "drawable-nodpi"
    nodpi.mkdir(parents=True, exist_ok=True)
    art.save(nodpi / "kira_artwork.png")
    _circle(face(art).resize((512, 512), Image.LANCZOS), 192).save(nodpi / "ic_notification_large.png")

    print("icons written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
