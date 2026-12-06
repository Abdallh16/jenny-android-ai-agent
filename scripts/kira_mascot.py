"""La mascotte di Kira dal disegno dell'utente.

Uso:  python3 scripts/kira_mascot.py SORGENTE.jpg

Sostituisce il **viso** dell'arte della mascotte con un ritaglio
dell'illustrazione, nei sorgenti (`android/image_source/*.PNG`, canvas
3000x3000), e poi rilancia `gen_pose_webp.py`, che ne ricava i webp della WebUI
con lo stesso nome e la stessa misura di prima: la WebUI non cambia, e l'elenco
degli asset dell'APK nemmeno.

Tre famiglie di sorgenti, e ognuna si tocca in modo diverso:

* ``face_*`` — la faccia da sola: si riscrive col viso nuovo, e basta.
* ``body_*`` — il corpo senza faccia: **non si tocca**. La faccia la mette la
  companion a runtime, e se qui ci finisse un viso il corpo si porterebbe
  dietro due facce sovrapposte.
* le pose cotte (``idle``, ``jenny-walk1``, ``hello1``, ``talk_1a``...) — il
  disegno intero con la faccia gia' dentro: si compone il viso nuovo **sopra**
  l'originale, che cosi' resta la posa e cambia solo la faccia. Il cerchio ha
  la stessa impronta della testa di prima, quindi la copre.

Prima dell'11/12/2026 questo script riscriveva *tutti* i sorgenti col viso: le
pose cotte diventavano un cerchio, i corpi pure, e nell'APK uscivano 23 webp
identici — la mascotte non si vedeva piu'.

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
FILL = 0.36
CENTER = (0.523, 0.34)
# Il rosa dei capelli di Jenny (hue ~320) e il lilla dell'illustrazione
# (hue ~265): quanto ruotare la tinta perche' testa e corpo siano lo stesso
# personaggio. Solo i pixel di capelli si spostano; pelle, vestito e occhi no.
HAIR_HUE = (295.0, 350.0)
HAIR_SHIFT = -55.0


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


def recolour(image: Image.Image) -> Image.Image:
    """Ruota la tinta dei capelli di Jenny verso il lilla dell'illustrazione."""
    import colorsys

    out = image.convert("RGBA")
    px = out.load()
    w, h = out.size
    lo, hi = HAIR_HUE
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a < 40:
                continue
            hh, sv, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
            hd = hh * 360
            if lo <= hd <= hi and sv > 0.25 and v > 0.2:
                nr, ng, nb = colorsys.hsv_to_rgb(((hd + HAIR_SHIFT) % 360) / 360, sv, v)
                px[x, y] = (int(nr * 255), int(ng * 255), int(nb * 255), a)
    return out


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    art = Image.open(sys.argv[1]).convert("RGB")
    composed = layer(head(art))
    faces, bodies, baked = targets()
    for path in faces:
        composed.save(path)
        print("face  ", path.name)
    for path in bodies:
        recolour(Image.open(path)).save(path)
        print("body  ", path.name)
    for path in baked:
        base = recolour(Image.open(path))
        base.alpha_composite(composed)
        base.save(path)
        print("baked ", path.name)
    subprocess.run([sys.executable, str(SRC / "gen_pose_webp.py")], check=True)
    return 0


def targets() -> tuple[list[Path], list[Path], list[Path]]:
    """Le due famiglie che si toccano: facce da sole, e pose cotte."""
    pngs = sorted(SRC.glob("*.PNG"))
    faces = [p for p in pngs if p.stem.startswith("face_")]
    bodies = [p for p in pngs if p.stem.startswith("body_")]
    baked = [
        p
        for p in pngs
        if not p.stem.startswith(("face_", "body_")) and p.stem != "icon"
    ]
    return faces, bodies, baked


if __name__ == "__main__":
    raise SystemExit(main())
