package com.flagdizero.jenny

import android.content.Context
import android.util.Log

/**
 * Il gateway e' voluto su, o sta dormendo?
 *
 * Il sonno per inattivita' esiste gia' (`KiraLifecycleBridge` → `sleepIfIdle`),
 * ma non bastava: sei strade diverse riaccendevano il service pochi minuti
 * dopo, e ognuna di loro non sapeva niente del sonno. Il risultato sul telefono
 * dell'utente era una notifica in foreground che tornava da sola, per sempre,
 * senza nessun lavoro dietro — il difetto che ha segnalato.
 *
 * Le sei strade, e cosa fa adesso ciascuna:
 *
 * - `BootReceiver`: non avvia piu' niente; ri-arma solo la sveglia della
 *   prossima scadenza salvata al sonno (l'AlarmManager azzera tutto al reboot).
 * - `Watchdog` e `AlarmClockFallback`: saltano il controllo e non si ri-armano.
 * - `GatewayWorker` (WorkManager, ogni 15 minuti): esce senza fare niente.
 * - `JennyApplication` (rete disponibile): non e' un motivo per svegliarla.
 * - `WakeReceiver` (sveglia di lavoro del cron): e' un motivo, e forza.
 *
 * La verita' sta in una preferenza e non in un `@Volatile`: il processo puo'
 * essere ucciso mentre dorme, e un flag in memoria morirebbe con lui — cioe'
 * tornerebbe "sveglia" per il solo fatto di essere stata ricreata.
 *
 * Chi dorme salva anche la prossima scadenza: e' l'unico dato che permette a
 * `BootReceiver` di rimettere su la catena del cron senza accendere il
 * runtime. Senza, un riavvio del telefono con un promemoria in agenda lo
 * perderebbe in silenzio.
 */
object GatewayQuiet {

    private const val TAG = "GatewayQuiet"
    private const val KEY_ASLEEP = "gatewayAsleep"
    private const val KEY_KEEP_AWAKE = "gatewayKeepAwake"
    private const val KEY_NEXT_DUE = "gatewayNextDueMs"
    private const val KEY_REASON = "gatewaySleepReason"
    private const val KEY_SLEPT_AT = "gatewaySleptAtMs"

    /** La prossima scadenza vista dall'ultimo tick del ciclo di vita.
     *
     *  In memoria e basta: la si scrive su disco solo quando si dorme, che e'
     *  l'unico momento in cui serve a qualcun altro. Un tick al minuto che
     *  scrivesse su disco sarebbe una scrittura al minuto per niente. */
    @Volatile
    var nextDueInMemoryMs: Long = 0L

    /**
     * "Resta su per Telegram": l'interruttore nella riga della schermata.
     *
     * Spento (default) la regola e' quella di sopra. Acceso, l'inattivita' non
     * la spegne: senza servizio non c'e' nessuno che ascolti Telegram, e la
     * notifica e' il prezzo che l'utente ha scelto di pagare per averlo. Sta
     * nella stessa preferenza del sonno perche' le due cose sono la stessa
     * domanda vista dai due lati, e perche' ogni strada di riavvio deve poterla
     * leggere senza passare da Python.
     */
    fun isKeepAwake(context: Context): Boolean = try {
        prefs(context).getBoolean(KEY_KEEP_AWAKE, false)
    } catch (e: Exception) {
        false
    }

    fun setKeepAwake(context: Context, enabled: Boolean): Boolean {
        val appContext = context.applicationContext
        try {
            prefs(appContext).edit().putBoolean(KEY_KEEP_AWAKE, enabled).commit()
            Log.i(TAG, "Keep awake for Telegram: $enabled")
        } catch (e: Exception) {
            Log.e(TAG, "Could not persist the keep-awake flag", e)
        }
        return isKeepAwake(appContext)
    }

    fun isAsleep(context: Context): Boolean {
        // Acceso l'interruttore, non dorme mai: una riga sola, cosi' nessuna
        // delle sei strade di riavvio deve ricordarsene per conto suo.
        return try {
            if (isKeepAwake(context)) false else prefs(context).getBoolean(KEY_ASLEEP, false)
        } catch (e: Exception) {
            // Nel dubbio "sveglia": non avviare e' un danno silenzioso (un
            // promemoria perso), avviare e' solo la notifica di prima.
            Log.w(TAG, "Could not read the sleep flag: assuming awake", e)
            false
        }
    }

    /** Perche' dorme, per la riga di stato in Impostazioni. */
    fun sleepReason(context: Context): String = try {
        prefs(context).getString(KEY_REASON, "") ?: ""
    } catch (e: Exception) {
        ""
    }

    /** Quando si e' addormentata, in millisecondi epoch (0 = mai). */
    fun sleptAtMs(context: Context): Long = try {
        prefs(context).getLong(KEY_SLEPT_AT, 0L)
    } catch (e: Exception) {
        0L
    }

    /** La prossima scadenza salvata al sonno (0 = niente in agenda). */
    fun nextDueMs(context: Context): Long = try {
        prefs(context).getLong(KEY_NEXT_DUE, 0L)
    } catch (e: Exception) {
        0L
    }

    fun noteNextDue(nextDueMs: Long) {
        nextDueInMemoryMs = nextDueMs
    }

    /** Addormenta: da qui in poi nessuna rete di sicurezza la rialza. */
    fun sleep(context: Context, reason: String, nextDueMs: Long) {
        val appContext = context.applicationContext
        try {
            prefs(appContext).edit()
                .putBoolean(KEY_ASLEEP, true)
                .putLong(KEY_NEXT_DUE, nextDueMs)
                .putString(KEY_REASON, reason)
                .putLong(KEY_SLEPT_AT, System.currentTimeMillis())
                .commit()
            Log.i(TAG, "Asleep ($reason), next due in ${(nextDueMs - System.currentTimeMillis()) / 1000}s")
        } catch (e: Exception) {
            Log.e(TAG, "Could not persist the sleep flag", e)
        }
    }

    /** Sveglia: qualcuno la vuole su, e le reti di sicurezza tornano armabili.
     *
     *  Ritorna `true` solo se c'e' stato un passaggio vero da dormiente a
     *  sveglia: chi chiama lo usa per ri-armare le catene una volta sola, non a
     *  ogni avvio. */
    fun wake(context: Context, reason: String): Boolean {
        val appContext = context.applicationContext
        if (!isAsleep(appContext)) return false
        try {
            prefs(appContext).edit().putBoolean(KEY_ASLEEP, false).commit()
            Log.i(TAG, "Awake again ($reason)")
        } catch (e: Exception) {
            Log.e(TAG, "Could not clear the sleep flag", e)
        }
        return true
    }

    /**
     * Ri-arma la sveglia della prossima scadenza dopo un riavvio.
     *
     * L'AlarmManager azzera le sveglie al reboot, quindi quella che Python
     * aveva armato non esiste piu'. Se dorme e in agenda c'e' qualcosa, si
     * ri-arma qui **senza** accendere il runtime: e' l'unica cosa che permette
     * un boot silenzioso e una scadenza che scatta lo stesso.
     *
     * Una scadenza gia' passata (telefono spento da giorni) merita un giro
     * vero: si avvia una volta, e il cron decide cosa recuperare.
     */
    fun rearmNextDue(context: Context, reason: String) {
        val appContext = context.applicationContext
        val due = nextDueMs(appContext)
        val now = System.currentTimeMillis()
        if (due <= 0L) {
            Log.i(TAG, "Asleep with nothing scheduled ($reason): staying down")
            return
        }
        if (due <= now) {
            Log.w(TAG, "Asleep with a job missed ${(now - due) / 1000}s ago ($reason): one catch-up run")
            GatewayStarter.ensureUp(appContext, reason = "boot/catch-up", force = true)
            return
        }
        // Request code 0 = "tutti": la sveglia di lavoro che Python riconosce
        // come tick generico, esattamente com'era prima del riavvio.
        val ok = PowerBridge.scheduleWake(appContext, due, 0)
        Log.i(TAG, "Next due job re-armed in ${(due - now) / 1000}s (ok=$ok, $reason)")
    }

    private fun prefs(context: Context) = JennyPrefs.of(context)
}
