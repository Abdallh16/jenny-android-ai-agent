package com.flagdizero.jenny

import android.app.Activity
import android.content.SharedPreferences
import android.os.Build
import android.util.Log
import androidx.appcompat.app.AlertDialog

/**
 * La richiesta che tiene Kira affidabile a schermo spento, **una volta sola**.
 *
 * Due cose di Android decidono se un promemoria arriva in orario: l'esenzione
 * batteria (da API 23: senza, il doze differisce cron e sveglie di minuti, e
 * su alcune ROM il processo viene congelato del tutto) e, da API 31, il
 * permesso «sveglie precise», che il manifest dichiara ma che Android consegna
 * **negato** a un'app che punta a 33 o più. Fino a qui l'app sapeva aprirne le
 * schermate ([MainActivity], dal pannello impostazioni) ma non lo chiedeva mai:
 * chi non passa da quelle impostazioni resta con i promemoria in ritardo senza
 * sapere perche'.
 *
 * Qui la richiesta parte da sola, al primo avvio in cui la UI è a schermo, con
 * parole normali e due pulsanti. Chi dice «non ora» non se la vede più: la
 * decisione si scrive in [JennyPrefs] **prima** di mostrare il dialogo, così un
 * kill a metà non la trasforma in un ciclo di richieste a ogni avvio.
 *
 * Non è un permesso runtime: nessuna finestra di sistema bloccante, nessun
 * `shouldShowRequestPermissionRationale`. Solo un Intent verso la schermata
 * giusta, che l'utente può anche chiudere senza concedere niente.
 */
object KiraPowerAsk {
    private const val TAG = "KiraPowerAsk"

    /** La richiesta è già stata mostrata (o saltata perché non serviva). */
    const val KEY_BATTERY_ASKED = "kira_battery_asked"

    /** L'utente ha toccato «Consenti»: resta il passo delle sveglie precise. */
    const val KEY_BATTERY_ALLOWED = "kira_battery_allowed"

    /** La schermata delle sveglie precise è già stata aperta una volta. */
    const val KEY_EXACT_ASKED = "kira_exact_alarm_asked"

    /**
     * Mostra la richiesta se c'è ancora qualcosa da chiedere.
     *
     * La chiamano `MainActivity.onResume` e `onPageFinished`: il resume è
     * l'unico punto che vede il ritorno dalla schermata di sistema (ed è lì che
     * si aggancia il secondo passo), la fine del caricamento è l'unico che sa
     * che c'è una UI sotto il dialogo invece del solo splash.
     *
     * *onboardingOnScreen* esiste perché al primo avvio la SPA mostra la
     * configurazione: una finestra di sistema in mezzo a quel flusso è la cosa
     * più sbagliata che si possa mettere davanti a un utente nuovo. Si rimanda
     * alla prima schermata vera.
     */
    fun maybeAsk(activity: Activity, onboardingOnScreen: Boolean) {
        if (onboardingOnScreen) return
        if (activity.isFinishing || activity.isDestroyed) return
        val prefs = JennyPrefs.of(activity)

        if (!prefs.getBoolean(KEY_BATTERY_ASKED, false)) {
            if (PowerBridge(activity).isBatteryExempt()) {
                // Già esente (installazione vecchia, o concesso a mano): non c'è
                // niente da chiedere, e il passo delle sveglie precise può
                // partire subito.
                askExactAlarm(activity, prefs)
                return
            }
            prefs.edit().putBoolean(KEY_BATTERY_ASKED, true).apply()
            showDialog(activity, prefs)
            return
        }

        // Già vista. Il secondo passo tocca solo a chi ha accettato: dopo un
        // «non ora» aprire un'altra schermata di sistema sarebbe la seconda
        // richiesta che questa classe esiste per non fare.
        if (!prefs.getBoolean(KEY_BATTERY_ALLOWED, false)) return
        askExactAlarm(activity, prefs)
    }

    private fun showDialog(activity: Activity, prefs: SharedPreferences) {
        activity.runOnUiThread {
            if (activity.isFinishing || activity.isDestroyed) return@runOnUiThread
            AlertDialog.Builder(activity)
                .setTitle(R.string.kira_power_title)
                .setMessage(R.string.kira_power_body)
                .setPositiveButton(R.string.kira_power_allow) { _, _ ->
                    prefs.edit().putBoolean(KEY_BATTERY_ALLOWED, true).apply()
                    requestBatteryExemption(activity)
                }
                .setNegativeButton(R.string.kira_power_later, null)
                .show()
        }
    }

    /**
     * Il passo delle sveglie precise: una volta, e solo dove il permesso esiste.
     *
     * Sotto Android 12 non c'è niente da chiedere ([PowerBridge.exactAlarmIntent]
     * risponde `null`) e questa funzione esce subito. Il flag si scrive **prima**
     * di aprire la schermata: se l'utente la chiude senza concedere, la domanda
     * non torna.
     */
    private fun askExactAlarm(activity: Activity, prefs: SharedPreferences) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) return
        if (prefs.getBoolean(KEY_EXACT_ASKED, false)) return
        if (PowerBridge(activity).canScheduleExactAlarms()) return
        prefs.edit().putBoolean(KEY_EXACT_ASKED, true).apply()
        if (!requestExactAlarmPermission(activity)) {
            Log.i(TAG, "No settings screen for the exact alarm permission on this build")
        }
    }

    /** Apre la richiesta di esenzione batteria. */
    fun requestBatteryExemption(activity: Activity) {
        activity.runOnUiThread {
            Intents.tryStart(
                activity,
                PowerBridge.batteryExemptionIntent(activity),
                TAG,
                "battery exemption request",
            )
        }
    }

    /**
     * Apre la schermata del permesso «sveglie precise».
     *
     * @return false quando la schermata non esiste su questa build: chi chiama
     *     (il ponte JS della UI) lo dice all'utente invece di lasciare il tocco
     *     senza conseguenze.
     */
    fun requestExactAlarmPermission(activity: Activity): Boolean {
        val intent = PowerBridge.exactAlarmIntent(activity) ?: return false
        val reachable = try {
            activity.packageManager.resolveActivity(intent, 0) != null
        } catch (e: Exception) {
            Log.w(TAG, "Cannot resolve the exact alarm settings screen", e)
            false
        }
        activity.runOnUiThread {
            Intents.tryStart(activity, intent, TAG, "exact alarm permission request")
        }
        return reachable
    }
}
