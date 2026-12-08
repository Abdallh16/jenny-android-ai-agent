"""La WebView dell'agente: immagini accese nel browser, terze parti ammesse.

Due difetti dal telefono, un solo posto (08/12/2026):

- **un'immagine generata dalla pagina non arrivava.** La sessione di browser
  teneva `loadsImagesAutomatically = false` (una scelta della ricerca, che le
  immagini non le guarda). Una pagina che *genera* un'immagine la tiene in un
  `blob:` **dentro** la pagina: finche' il browser non la carica, quel blob non
  esiste, e `save_image` non ha niente da leggere;
- **un accesso Google rispondeva «permesso negato»** dentro Kira e funzionava
  in Chrome. I cookie di terze parti non erano mai stati accesi per questa
  WebView: la pagina si apre, l'account non c'e'.
"""

from __future__ import annotations

from support.kotlin_source import function_body, read_source

WEBVIEW = read_source("HiddenWebView")
BRIDGE = read_source("JennyBrowserBridge")


def test_the_webview_takes_images_as_a_flag() -> None:
    signature = WEBVIEW[WEBVIEW.index("fun create(") : WEBVIEW.index("fun create(") + 400]
    assert "images: Boolean = false" in signature, "la ricerca non deve pagare le immagini"
    assert "settings.loadsImagesAutomatically = images" in function_body(WEBVIEW, "create")


def test_the_browser_session_turns_them_on() -> None:
    assert "HiddenWebView.create(appContext, TAG, images = true)" in BRIDGE


def test_third_party_cookies_are_accepted() -> None:
    body = function_body(WEBVIEW, "create")
    assert "setAcceptThirdPartyCookies(this, true)" in body
