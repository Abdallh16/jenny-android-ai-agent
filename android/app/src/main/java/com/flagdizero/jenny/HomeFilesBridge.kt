package com.flagdizero.jenny

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.Settings
import android.util.Log
import java.io.File
import org.json.JSONObject

/**
 * La casa di Kira, e l'interruttore che le darebbe **tutti** i file del telefono.
 *
 * La casa e' la cartella privata dell'app (`filesDir/workspace`): quella che i
 * tool dei file possono leggere e scrivere senza nessun permesso, e quella che
 * `Download/Kira` non e' (la' ci finisce una **copia** di quel che l'utente
 * chiede di avere in mano, v. [KiraFilesBridge]).
 *
 * L'interruttore e' spento di serie e resta spento finche' l'utente non lo
 * accende in Impostazioni. Acceso vuol dire che `Environment
 * .isExternalStorageManager()` e' vero **e** la preferenza e' accesa: il primo
 * da' il permesso, la seconda dice che e' una scelta e non un residuo. Un
 * permesso concesso e poi revocato dalle impostazioni di sistema spegne il
 * confine da solo, senza che questa app debba accorgersene.
 *
 * **Da Android 11 in su.** Sotto non esiste `MANAGE_EXTERNAL_STORAGE`, e con
 * `targetSdk 36` nemmeno `requestLegacyExternalStorage` (vale solo a targetSdk
 * 29): su Android 10 la strada per i file fuori dalla casa e' il selettore di
 * sistema (SAF), non un permesso. Qui lo si dice invece di fingere un
 * interruttore che non puo' accendersi.
 */
class HomeFilesBridge(private val context: Context) {

    /** La casa, in chiaro: la legge Python per i suoi messaggi. */
    fun homePath(): String = File(context.filesDir, "workspace").absolutePath

    /** `"on"` se questo Android sa chiedere tutti i file, `"off"` se no. */
    fun available(): String = if (Build.VERSION.SDK_INT >= 30) "on" else "off"

    /** Il confine e' aperto **adesso**? Permesso di sistema e scelta dell'utente. */
    fun allFiles(): Boolean {
        if (Build.VERSION.SDK_INT < 30) return false
        val allowed = try {
            Environment.isExternalStorageManager()
        } catch (e: Exception) {
            Log.w(TAG, "could not read the all-files permission", e)
            false
        }
        return allowed && prefs().getBoolean(KEY_ALL_FILES, false)
    }

    /**
     * Accende o spegne la scelta. Accendendola senza il permesso di sistema si
     * apre la schermata giusta: la preferenza e' gia' scritta, quindi al
     * ritorno il confine e' aperto senza altri passaggi.
     */
    fun setAllFiles(enabled: Boolean): String {
        prefs().edit().putBoolean(KEY_ALL_FILES, enabled).apply()
        if (!enabled) return state()
        val allowed = try {
            Build.VERSION.SDK_INT >= 30 && Environment.isExternalStorageManager()
        } catch (e: Exception) {
            false
        }
        if (allowed) return state()
        return requestAllFiles()
    }

    /** Apre la schermata di sistema dei permessi «tutti i file» per questa app. */
    fun requestAllFiles(): String {
        if (Build.VERSION.SDK_INT < 30) return state()
        try {
            val intent = Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION)
                .setData(Uri.parse("package:${context.packageName}"))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            context.startActivity(intent)
        } catch (e: Exception) {
            Log.w(TAG, "the all-files settings screen did not open", e)
        }
        return state()
    }

    /** Lo stato per la riga in Impostazioni: si legge sempre, non si indovina. */
    fun state(): String = JSONObject()
        .put("available", available() == "on")
        .put("enabled", allFiles())
        .put("asked", prefs().getBoolean(KEY_ALL_FILES, false))
        .toString()

    private fun prefs() = context.getSharedPreferences("kira_home", Context.MODE_PRIVATE)

    companion object {
        private const val TAG = "KiraHomeFiles"
        private const val KEY_ALL_FILES = "allFiles"
    }
}
