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

    /** Quando la UI e' sparita l'ultima volta (0 = mai vista). Serve alla
     *  finestra calda: v. `KiraLifecycleBridge.WARM_MS`. */
    @Volatile
    var hiddenAtMs: Long = 0L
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
        // La notifica segue **`working`**, non `running`: Python dice `running`
        // anche per un lucchetto di sessione fermo da un giorno (prudenza sul
        // sonno), e `working` quando c'e' stato un segno di vita negli ultimi
        // dieci minuti. Senza il campo si ricade su `running`, che e' quel che
        // faceva prima (08/12/2026).
        val working = if (report.has("working")) report.optBoolean("working", running) else running
        val nextDueMs = report.optLong("nextDueMs", 0L)
        val reason = report.optString("reason", "")
        // La ragione in forma traducibile (`IdleReport.code`): il corpo della
        // notifica dice cosa sta facendo davvero, non la frase generica.
        val code = report.optString("code", "")

        // La scadenza serve anche quando non si dorme: e' quella che `sleepIfIdle`
        // scrive su disco, e senza di lei un riavvio del telefono non saprebbe
        // quando rimettere su il gateway.
        GatewayQuiet.noteNextDue(nextDueMs)

        val live = service ?: return """{"sleep":false,"reason":"the gateway is not running"}"""
        live.setWorking(working, code)
        // "Resta su per Telegram": l'utente ha scelto la notifica in cambio
        // dell'ascolto. Vale prima di ogni altra ragione.
        if (GatewayQuiet.isKeepAwake(context)) {
            return """{"sleep":false,"reason":"keep-awake for Telegram"}"""
        }
        if (running) return """{"sleep":false,"reason":"working"}"""
        if (KiraUi.visible) return """{"sleep":false,"reason":"the ui is open"}"""
        // Finestra calda: chi ha appena chiuso l'app la riapre quasi sempre
        // entro pochi secondi (copiare qualcosa, tornare da un'altra app), e
        // un avvio a freddo di Python costa piu' di quei minuti di riposo. La
        // notifica resta, ma dice che e' in riposo — e sparisce dopo.
        val hidden = KiraUi.hiddenAtMs
        if (hidden > 0L && System.currentTimeMillis() - hidden < WARM_MS) {
            return """{"sleep":false,"reason":"the app was just closed"}"""
        }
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

    /**
     * Lo stato del sonno, per la riga in Impostazioni (``gateway.status``).
     *
     * Un metodo e non un campo: la preferenza puo' cambiare fra una chiamata e
     * l'altra, e un valore letto una volta sola resterebbe fermo al primo
     * sonno. Il ponte e' gia' istanziato per il ``sync``, quindi non costa
     * niente in piu'.
     */
    fun keepAwake(): Boolean = GatewayQuiet.isKeepAwake(context)

    fun setKeepAwake(enabled: Boolean): String {
        val saved = GatewayQuiet.setKeepAwake(context, enabled)
        // La notifica lo dice subito, senza aspettare il tick del minuto: e' la
        // riga che spiega perche' resta su.
        GatewayService.instance?.refreshNotification()
        return JSONObject().put("keepAwake", saved).toString()
    }

    fun sleepState(): String = JSONObject()
        .put("asleep", GatewayQuiet.isAsleep(context))
        .put("keepAwake", GatewayQuiet.isKeepAwake(context))
        .put("sleepReason", GatewayQuiet.sleepReason(context))
        .put("nextDueMs", GatewayQuiet.nextDueMs(context))
        .put("sleptAtMs", GatewayQuiet.sleptAtMs(context))
        .toString()

    companion object {
        /** La stessa tolleranza di `lifecycle.DEFAULT_GRACE_MS`: spegnersi per
         *  riaccendersi fra due minuti costa piu' di quel che risparmia. */
        private const val GRACE_MS = 5 * 60 * 1000L

        /** Quanto resta su dopo che l'app si e' chiusa.
         *
         *  Non e' pigrizia: e' il tempo di un avvio a freddo di Python, che
         *  l'utente pagherebbe *ogni* volta che riapre l'app per un secondo.
         *  Tre minuti coprono il caso vero (tornare da un'altra app) e
         *  lasciano la notte senza notifica. */
        private const val WARM_MS = 3 * 60 * 1000L
    }
}
