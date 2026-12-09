package com.flagdizero.jenny

import android.content.Context
import android.webkit.WebView

/**
 * Il socket dei DevTools della WebView, acceso anche nella build di release.
 *
 * Perche' serve: e' l'unico modo perche' Kira tocchi la pagina con un tocco
 * vero (`Input.dispatchTouchEvent`) invece di un `el.click()` che i controlli di
 * Google ignorano. Senza questo interruttore la WebView non apre il socket
 * `webview_devtools_remote_<pid>`, e la connessione viene rifiutata: il 09/12 il
 * registro del telefono diceva esattamente «Connection refused», perche'
 * l'unico punto che accendeva l'interruttore (``AgenticSearchBridge``) lo faceva
 * solo nelle build debuggabili.
 *
 * Il prezzo, detto chiaro: con l'interruttore acceso, chi ha adb sul telefono
 * (cioe' chi ha gia' il controllo del dispositivo) puo' ispezionare la pagina
 * della sessione. E' lo stesso potere che ha su tutto il resto, e in cambio la
 * pagina si tocca davvero. Va acceso **prima** di creare la WebView: vale per
 * quelle create dopo.
 */
object KiraDevtools {
    @Volatile
    private var done = false

    fun enableOnce(context: Context) {
        if (done) return
        done = true
        try {
            WebView.setWebContentsDebuggingEnabled(true)
            KiraLog.write(context, "devtools: webview debugging on")
        } catch (e: Exception) {
            KiraLog.write(
                context,
                "devtools: could not enable webview debugging: ${e.javaClass.simpleName}: ${e.message}",
            )
        }
    }
}
