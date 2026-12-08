package com.flagdizero.jenny

import android.content.Context
import android.util.Log
import android.view.View
import android.webkit.ConsoleMessage
import android.webkit.WebChromeClient
import android.webkit.PermissionRequest
import android.webkit.WebSettings
import android.webkit.WebView

/**
 * La WebView nascosta con cui l'agente naviga: la ricerca e il fetch
 * (`AgenticSearchBridge`) e la sessione di browser (`JennyBrowserBridge`).
 *
 * Le due la creavano con le stesse undici impostazioni e lo stesso User-Agent
 * copiato due volte: qui una volta. Resta a ciascuna quel che è suo — il
 * `WebViewClient` (la ricerca lo cambia a ogni chiamata, il browser ha il suo
 * filtro SSRF), il profilo separato del browser, e l'abilitazione del
 * debugging, che è di processo e sta in `AgenticSearchBridge`.
 */
object HiddenWebView {

    /** Un telefono qualunque: certi siti servono una pagina diversa, o un
     *  muro, a uno User-Agent da WebView.
     *
     *  **Ma non uno inventato.** Fino all'08/12/2026 questa costante diceva
     *  «Android 14; SM-S918B; Chrome/125» su qualunque telefono, compreso il suo
     *  J6 con Android 10: uno User-Agent che non combacia con la piattaforma e'
     *  esattamente cio' che i controlli di Google guardano, e AI Studio
     *  rispondeva «permesso negato» dentro Kira e funzionava in Chrome. Qui si
     *  parte dallo User-Agent vero della WebView del telefono (modello,
     *  versione di Android e versione di Chrome giusti) e si toglie solo il
     *  token `wv` e il suffisso `Version/x.y`, che sono le due cose che
     *  dichiarano «sono una WebView»: resta la stessa macchina, senza la
     *  maschera sbagliata. */
    fun userAgent(context: Context): String {
        val base = try {
            WebSettings.getDefaultUserAgent(context)
        } catch (e: Exception) {
            "Mozilla/5.0 (Linux; Android 10) AppleWebKit/537.36 (KHTML, like Gecko) " +
                "Chrome/125.0.0.0 Mobile Safari/537.36"
        }
        return base
            .replace("; wv", "")
            .replace(Regex("""\s*Version/\d+(\.\d+)*"""), "")
            .trim()
    }

    /**
     * JS acceso, niente zoom, niente finestre aperte dagli script, mai contenuto
     * misto; `GONE`. La console della pagina finisce in logcat sotto *tag*, con
     * la sorgente se *logSource* (alla ricerca serve sapere da quale script
     * viene un errore, al browser basta la riga).
     *
     * **Le immagini si accendono a parte** (`images`). Alla ricerca non
     * servono — costa dati e tempo — ma alla sessione di browser si', e non per
     * estetica: una pagina che *genera* un'immagine (Gemini, un editor) la tiene
     * in un `blob:` dentro la pagina, e finche' il browser non la carica quel
     * blob non esiste: `save_image` non ha niente da leggere e il download non
     * parte (08/12/2026).
     */
    fun create(
        context: Context,
        tag: String,
        logSource: Boolean = false,
        images: Boolean = false,
    ): WebView =
        WebView(context).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.databaseEnabled = true
            settings.setSupportZoom(false)
            settings.builtInZoomControls = false
            settings.displayZoomControls = false
            settings.loadsImagesAutomatically = images
            // I cookie di terze parti servono ai flussi di accesso (Google in
            // testa): senza, la pagina si apre ma l'account non c'e', e il sito
            // risponde «permesso negato» invece di mostrare la richiesta.
            android.webkit.CookieManager.getInstance().setAcceptThirdPartyCookies(this, true)
            settings.mediaPlaybackRequiresUserGesture = true
            settings.javaScriptCanOpenWindowsAutomatically = false
            settings.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            settings.userAgentString = userAgent(context)
            visibility = View.GONE
            webChromeClient = object : WebChromeClient() {
                /**
                 * Le permission della pagina (microfono, camera, MIDI, media
                 * protetti) e, per quello che conta qui, gli appunti: senza
                 * questo override la WebView **rifiuta tutto in silenzio**, e
                 * una pagina con un pulsante «copia» non copia niente
                 * (08/12/2026). Si concede quel che la pagina chiede: e' il
                 * browser dell'utente, aperto da lui, sulle sue pagine.
                 */
                override fun onPermissionRequest(request: PermissionRequest?) {
                    try {
                        request?.grant(request.resources)
                        Log.i(tag, "Page permission granted: ${request?.resources?.joinToString()}")
                    } catch (e: Exception) {
                        Log.w(tag, "Page permission refused: ${e.javaClass.simpleName}")
                    }
                }

                override fun onConsoleMessage(msg: ConsoleMessage?): Boolean {
                    val where = if (logSource) {
                        "${msg?.sourceId()}:${msg?.lineNumber()}"
                    } else {
                        "${msg?.lineNumber()}"
                    }
                    Log.d(tag, "JS console [$where] ${msg?.message()}")
                    return super.onConsoleMessage(msg)
                }
            }
        }
}
