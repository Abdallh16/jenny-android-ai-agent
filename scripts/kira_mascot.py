"""La mascotte di Kira dal disegno dell'utente.

Uso:  python3 scripts/kira_mascot.py SORGENTE.jpg

Riscrive i **sorgenti** dell'arte della mascotte
(`android/image_source/*.PNG`, canvas 3000x3000) con un ritaglio del viso
dell'illustrazione, e poi rilancia `gen_pose_webp.py`, che ne ricava i webp
della WebUI con lo stesso nome e la stessa misura di prima: la WebUI non
cambia, e l'elenco degli asset dell'APK nemmeno.

Perche' i sorgenti e non i webp: `tests/webui/test_mascot_layer_sources.py`
verifica che corpo + faccia ricompongano la posa cotta. Un webp sostituito a
mano lascerebbe quella prova a mentire sul contenuto vero.

Il viso e' ritagliato in un cerchio con il bordo **netto** (alfa 0 o 255): la
prova della ricomposizione confronta i pixel, e un bordo sfumato non
ricomporrebbe se stesso. La levigatezza la da' la riduzione a 768 px.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "android" / "image_source"

# Il viso nell'illustrazione 1254x1254: occhi, guance, sorriso e la molletta a
# forma di gatto, con un margine perche' il cerchio non tagli i capelli.
FACE_BOX = (0.11, 0.06, 0.79, 0.74)
CANVAS = 3000
# Quanto e dove il viso sta sul canvas: la stessa impronta del personaggio di
# prima (46% in larghezza, centro a 0.52/0.51), cosi' la mascotte non cambia
# misura dentro l'interfaccia e nulla si sposta.
FILL = 0.48
CENTER = (0.52, 0.51)


def head(art: Image.Image) -> Image.Image:
    w, h = art.size
    box = (
        int(FACE_BOX[0] * w), int(FACE_BOX[1] * h),
        int(FACE_BOX[2] * w), int(FACE_BOX[3] * h),
    )
    crop = art.crop(box)
    side = min(crop.size)
    left = (crop.width - side) // 2
    top = (crop.height - side) // 2
    return crop.crop((left, top, left + side, top + side))


def layer(face: Image.Image) -> Image.Image:
    """Il viso sul canvas 3000x3000, dentro un cerchio dall'alfa netto."""
    side = int(CANVAS * FILL)
    art = face.resize((side, side), Image.LANCZOS).convert("RGBA")
    mask = Image.new("L", (side, side), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, side - 1, side - 1), fill=255)
    out = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    x = int(CANVAS * CENTER[0] - side / 2)
    y = int(CANVAS * CENTER[1] - side / 2)
    out.paste(art, (x, y), mask)
    return out


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    art = Image.open(sys.argv[1]).convert("RGB")
    composed = layer(head(art))
    targets = sorted(
        p for p in SRC.glob("*.PNG") if p.stem != "icon" and p.stem.lower() != "jenny-face-test"
    )
    for path in targets:
        composed.save(path)
        print("wrote", path.name)
    subprocess.run([sys.executable, str(SRC / "gen_pose_webp.py")], check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
