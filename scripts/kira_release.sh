#!/usr/bin/env bash
# Costruisce l'APK di release di Kira, con l'arte dell'utente iniettata.
#
# L'arte non sta nel repository (e' dell'utente, senza licenza): questo script
# la prende da un file locale, ne rigenera icone e mascotte, e compila. Senza
# il file si ferma subito invece di produrre un APK con l'arte di Jenny.
#
#   scripts/kira_release.sh /percorso/illustrazione.jpg
#
# Richiede JAVA_HOME e ANDROID_HOME (vedi ~/env.sh) e la chiave di firma nelle
# stesse variabili che usa la CI: JENNY_KEYSTORE_PATH, JENNY_KEYSTORE_PASSWORD,
# JENNY_KEY_ALIAS, JENNY_KEY_PASSWORD.
set -euo pipefail

ART="${1:-}"
if [[ -z "$ART" || ! -f "$ART" ]]; then
  echo "usage: $0 /path/to/artwork.jpg" >&2
  exit 2
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "== icons"
python3 scripts/kira_icon.py "$ART"
echo "== mascot"
python3 scripts/kira_mascot.py "$ART"

echo "== build"
cd android
./gradlew --no-daemon assembleFossRelease

APK=$(ls app/build/outputs/apk/foss/release/*.apk | head -1)
echo "== verify"
"$ANDROID_HOME"/build-tools/*/apksigner verify --print-certs "$APK" | head -5
sha256sum "$APK"
ls -l "$APK"
