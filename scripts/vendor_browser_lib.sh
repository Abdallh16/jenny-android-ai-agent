#!/usr/bin/env bash
#
# Ricostruisce `android/app/src/main/res/raw/browser_lib.js`.
#
# Il motore di pagina di Kira gira nella WebView del telefono: non c'e' un
# bundler a runtime, quindi le tre librerie (dom-accessibility-api, @medv/finder,
# text-field-edit) sono compilate qui e il risultato e' **committato**. La CI non
# installa npm per costruire l'APK: il file generato e' sorgente come gli altri.
#
# Quando rilanciarlo: quando una delle tre versioni cambia. Le versioni sono
# pinnate qui sotto, come le dipendenze Python dell'extra `dev`, perche' senza
# pin ogni ricostruzione prenderebbe l'ultima uscita e il file committato non
# corrisponderebbe piu' a niente.
#
# Uso: scripts/vendor_browser_lib.sh
set -euo pipefail

DAPI="0.7.1"
FINDER="4.0.2"
TEXTFIELD="4.1.1"
ESBUILD="0.25.10"

repo="$(cd "$(dirname "$0")/.." && pwd)"
out="$repo/android/app/src/main/res/raw/browser_lib.js"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

cp "$repo/scripts/browser_lib/entry.js" "$work/entry.js"
cd "$work"
npm init -y >/dev/null 2>&1
npm install --no-audit --no-fund --silent \
    "dom-accessibility-api@$DAPI" "@medv/finder@$FINDER" "text-field-edit@$TEXTFIELD" "esbuild@$ESBUILD"

./node_modules/.bin/esbuild entry.js \
    --bundle --minify --format=iife --target=es2017 --outfile=bundle.js

{
  cat <<BANNER
// GENERATO da scripts/vendor_browser_lib.sh — non modificare a mano.
//
// Librerie compilate per il motore di pagina di Kira (browser_agent.js):
//   dom-accessibility-api $DAPI — MIT — https://github.com/eps1lon/dom-accessibility-api
//   @medv/finder $FINDER — MIT — https://github.com/antonmedv/finder
//   text-field-edit $TEXTFIELD — MIT — https://github.com/fregante/text-field-edit
// Compilate con esbuild $ESBUILD (MIT), formato IIFE, target es2017.
//
// Ogni libreria e' distribuita con la sua licenza MIT; i testi integrali sono
// in scripts/browser_lib/licenses/ (uno per libreria). Il file e' autonomo:
// definisce window.__kiraLib e non tocca nient'altro nella pagina.
BANNER
  cat bundle.js
} > "$out"

printf '%s\n' "scritto $out ($(wc -c < "$out") byte)"
