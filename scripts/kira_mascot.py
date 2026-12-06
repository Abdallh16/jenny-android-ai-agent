"""La mascotte di Kira: i disegni di Jenny, con i capelli lilla.

Uso:  python3 scripts/kira_mascot.py

Non si compone niente e non si ridisegna niente. Ogni sorgente in
``android/image_source/*.PNG`` e' quello di sempre: l'unica cosa che cambia e'
la **tinta dei capelli**, che dal rosa di Jenny passa al lilla dell'identita' di
Kira. Ogni altro pixel resta identico, e il controllo in fondo a questo file lo
verifica sorgente per sorgente invece di fidarsi.

Perche' cosi': la mascotte e' il personaggio di Jenny, e l'utente l'ha chiesto
esplicitamente (68362208). Un viso incollato sopra, o un corpo ridisegnato, non
e' una ricolorazione — e' un'altra mascotte con i suoi difetti di registro.

Il difetto che questa versione non deve far tornare (68044151): la versione
precedente riscriveva *tutti* i sorgenti con lo stesso canvas, quindi nell'APK
uscivano 23 webp identici da 31288 byte e la figura non c'era piu'. Il controllo
finale confronta i file prodotti fra loro e fallisce se due sono uguali.

Tutto passa da ``convert("HSV")`` e dalle maschere di PIL, non da un ciclo
Python sui pixel: il canvas e' 3000x3000 e i sorgenti sono trentasei, e un giro
in Python costava tre minuti di build per dire la stessa cosa.

Dopo la ricolorazione rilancia ``gen_pose_webp.py``, che rifa' i webp della
WebUI con gli stessi nomi e le stesse misure di prima.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "android" / "image_source"
OUT = ROOT / "jenny" / "templates" / "ui" / "assets"

# Il rosa dei capelli di Jenny sta intorno a hue 320, il lilla dell'identita' di
# Kira intorno a 265. PIL tiene la tinta in 0-255, quindi i gradi si convertono:
# 360 gradi = 255. La saturazione e il valore non si toccano, cosi' ombre e
# riflessi restano quelli del disegno.
HAIR_HUE = (295.0, 350.0)
HAIR_SHIFT = -55.0
# Sotto questa saturazione un pixel e' grigio o pelle chiara e non e' capelli:
# senza la soglia il viso e le mani si tingerebbero di viola.
HAIR_MIN_SAT = 0.25
HAIR_MIN_VAL = 0.2
# Sotto questa opacita' il pixel e' bordo o niente.
MIN_ALPHA = 40


def _scale(degrees: float) -> int:
    return int(round(degrees * 255 / 360)) % 256


def hair_mask(rgba: Image.Image) -> Image.Image:
    """I pixel che la ricolorazione ha il diritto di toccare, come maschera L."""
    hsv = rgba.convert("HSV")
    hue, sat, val = hsv.split()
    low, high = _scale(HAIR_HUE[0]), _scale(HAIR_HUE[1])
    by_hue = hue.point(lambda x: 255 if low <= x <= high else 0)
    by_sat = sat.point(lambda x: 255 if x > HAIR_MIN_SAT * 255 else 0)
    by_val = val.point(lambda x: 255 if x > HAIR_MIN_VAL * 255 else 0)
    opaque = rgba.getchannel("A").point(lambda x: 255 if x >= MIN_ALPHA else 0)
    return ImageChops.multiply(ImageChops.multiply(by_hue, by_sat), ImageChops.multiply(by_val, opaque))


def recolour(image: Image.Image) -> Image.Image:
    """Ruota la tinta dei soli capelli. Tutto il resto esce com'era."""
    rgba = image.convert("RGBA")
    mask = hair_mask(rgba)
    hsv = rgba.convert("HSV")
    hue, sat, val = hsv.split()
    # Il segno conta: la tinta si sposta di HAIR_SHIFT gradi in avanti, e la
    # scala di PIL non e' modulare come i gradi. Con il resto a 256 il rosa
    # finiva a 13 gradi, cioe' biondo.
    delta = int(round(HAIR_SHIFT * 255 / 360))
    rotated = hue.point(lambda x: (x + delta) % 256)
    shifted = Image.merge("HSV", (rotated, sat, val)).convert("RGBA")
    shifted.putalpha(rgba.getchannel("A"))
    out = rgba.copy()
    out.paste(shifted, (0, 0), mask)
    return out


def sources() -> list[Path]:
    """Tutti i sorgenti tranne l'icona, che la fa ``kira_icon.py``."""
    return [p for p in sorted(SRC.glob("*.PNG")) if p.stem != "icon"]


def verify(before: Image.Image, after: Image.Image, name: str) -> int:
    """Nessun pixel fuori dai capelli cambia, e i capelli cambiano davvero."""
    a = before.convert("RGBA")
    b = after.convert("RGBA")
    allowed = hair_mask(a)
    diff = ImageChops.difference(a, b).convert("L")
    changed = diff.point(lambda x: 255 if x else 0)
    outside = ImageChops.subtract(changed, allowed)
    if outside.getbbox() is not None:
        stray = sum(1 for value in outside.getdata() if value)
        raise SystemExit(
            f"{name}: {stray} pixel cambiati fuori dai capelli - la ricolorazione "
            "deve toccare solo la tinta dei capelli"
        )
    inside = ImageChops.multiply(changed, allowed)
    changed_hair = sum(1 for value in inside.getdata() if value)
    if allowed.getbbox() is not None and not changed_hair:
        raise SystemExit(f"{name}: nessun pixel di capelli cambiato, la tinta e' rimasta rosa")
    return changed_hair


def main() -> int:
    art = sources()
    if not art:
        raise SystemExit("nessun sorgente in android/image_source")
    digests: dict[str, str] = {}
    for path in art:
        original = Image.open(path).convert("RGBA")
        recoloured = recolour(original)
        changed = verify(original, recoloured, path.name)
        recoloured.save(path)
        digests[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        print(f"{path.name}: {changed} pixel di capelli")
    # La trappola del 68044151: se due sorgenti escono identici, la figura e'
    # sparita e l'APK spedisce la stessa immagine ventitre' volte.
    duplicates = len(digests) - len(set(digests.values()))
    if duplicates:
        raise SystemExit(f"{duplicates} sorgenti identici fra loro: la mascotte e' rotta")
    subprocess.run([sys.executable, str(SRC / "gen_pose_webp.py")], check=True)
    webp = sorted(OUT.glob("jenny-*.webp"))
    webp_digests = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in webp}
    if len(set(webp_digests.values())) != len(webp_digests):
        raise SystemExit("due webp esportati sono identici: la mascotte e' rotta")
    print(f"ok: {len(digests)} sorgenti, {len(webp_digests)} webp distinti")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
