package com.flagdizero.jenny

import android.content.Context
import org.json.JSONObject

/**
 * La UI di Kira e' davanti all'utente?
 *
 * Letta da [KiraLifecycleBridge] per non far dormire il gateway mentre
 * qualcuno sta guardando la chat: la WebView della SPA vive nel processo del
 * service, e spegnerlo sotto gli occhi dell'utente vorrebbe dire una schermata
 * che smette di rispondere. La scrive `MainActivity` in `onResume`/`onPause`.
 */
object KiraUi {
    @Volatile
    var visible: Boolean = false
}

/**
 * Il ponte del ciclo di vita: Python manda una fotografia, Kotlin decide.
 *
 * La regola e' la stessa di `jenny/runtime/lifecycle.py::decide`, e sta qui per
 * l'unica cosa che Python non puo' fare: togliere la notifica e fermare il
 * service. Nel dubbio si resta su — un processo che dorme quando non doveva
 * perde un turno o un promemoria, e costa piu' di un'ora di batteria.
 *
 * Il risveglio non passa da qui: la sveglia esatta per la prossima scadenza e'
 * gia' armata da Python (`power.schedule_wake`) e `WakeReceiver` rimette su il
 * service. Questo ponte spegne soltanto, e solo quando non c'e' niente in
 * corso, niente in coda, nessuna UI davanti e nessuna scadenza vicina.
 */
class KiraLifecycleBridge(private val context: Context) {

    /** Il servizio vivo, o `null` se il gateway non gira: senza, non c'e' niente da spegnere. */
    private val service: GatewayService?
        get() = GatewayService.instance

    fun sync(json: String): String {
        val report = try {
            JSONObject(json)
        } catch (_: Exception) {
            return """{"sleep":false,"reason":"unreadable report"}"""
        }
        // Prudente: un campo mancante vale "sta lavorando", mai "puoi dormire".
        val running = if (report.has("running")) report.optBoolean("running", true) else true
        val nextDueMs = report.optLong("nextDueMs", 0L)
        val reason = report.optString("reason", "")

        val live = service ?: return """{"sleep":false,"reason":"the gateway is not running"}"""
        live.setWorking(running)
        if (running) return """{"sleep":false,"reason":"working"}"""
        if (KiraUi.visible) return """{"sleep":false,"reason":"the ui is open"}"""
        if (nextDueMs > 0 && nextDueMs - System.currentTimeMillis() <= GRACE_MS) {
            return """{"sleep":false,"reason":"a job is due soon"}"""
        }
        // Non si scende qui: si dice a Python di spegnersi per bene, e sara'
        // lui a tornare — allora il thread del gateway esce, e solo dopo il
        // service scende (`requestSleep`). Fermare il service adesso lasciava
        // Python e la WebView vivi nel processo con i canali aperti.
        live.requestSleep(reason)
        return """{"sleep":true,"shutdown":true,"reason":${JSONObject.quote(reason)}}"""
    }

    companion object {
        /** La stessa tolleranza di `lifecycle.DEFAULT_GRACE_MS`: spegnersi per
         *  riaccendersi fra due minuti costa piu' di quel che risparmia. */
        private const val GRACE_MS = 5 * 60 * 1000L
    }
}
