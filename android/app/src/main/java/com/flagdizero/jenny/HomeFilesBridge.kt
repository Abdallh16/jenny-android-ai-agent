package com.flagdizero.jenny

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.Settings
import android.util.Log
import androidx.core.content.ContextCompat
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
 * **Due meccanismi, un interruttore (07/12/2026).** Da Android 11 il permesso
 * largo e' `MANAGE_EXTERNAL_STORAGE`, e si concede da una schermata di sistema
 * (`ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION`). Su Android 10 e sotto
 * quella schermata non esiste: li' il confine si apre con i permessi runtime
 * READ/WRITE_EXTERNAL_STORAGE, che con `requestLegacyExternalStorage="true"`
 * nel manifest (onorato su Android 10 anche con targetSdk alto) danno davvero
 * accesso largo. La riga in Impostazioni e' una sola; a cambiare e' cosa chiede
 * `setAllFiles`, e `mechanism()` dice alla casa quale dei due sta guardando,
 * cosi' il testo sotto l'interruttore e' quello vero per quel telefono.
 */
class HomeFilesBridge(private val context: Context) {

    /** La casa, in chiaro: la legge Python per i suoi messaggi. */
    fun homePath(): String = File(context.filesDir, "workspace").absolutePath

    /** `"on"` se questo Android sa dare tutti i file, `"off"` se no. */
    fun available(): String = if (Build.VERSION.SDK_INT >= 23) "on" else "off"

    /** Come si apre il confine qui: la schermata «tutti i file» o il permesso
     *  di storage. La casa lo mostra sotto l'interruttore invece di spiegare
     *  una strada che su questo telefono non c'e'. */
    fun mechanism(): String = when {
        Build.VERSION.SDK_INT >= 30 -> "manage_external_storage"
        Build.VERSION.SDK_INT >= 23 -> "storage_permission"
        else -> "none"
    }

    /** Il permesso di storage concesso? Solo sotto Android 11 conta. */
    private fun hasStoragePermission(): Boolean =
        ContextCompat.checkSelfPermission(
            context, Manifest.permission.READ_EXTERNAL_STORAGE
        ) == PackageManager.PERMISSION_GRANTED &&
            ContextCompat.checkSelfPermission(
                context, Manifest.permission.WRITE_EXTERNAL_STORAGE
            ) == PackageManager.PERMISSION_GRANTED

    /** Il confine e' aperto **adesso**? Permesso di sistema e scelta dell'utente. */
    fun allFiles(): Boolean {
        if (!prefs().getBoolean(KEY_ALL_FILES, false)) return false
        return if (Build.VERSION.SDK_INT >= 30) {
            try {
                Environment.isExternalStorageManager()
            } catch (e: Exception) {
                Log.w(TAG, "could not read the all-files permission", e)
                false
            }
        } else {
            hasStoragePermission()
        }
    }

    /**
     * Accende o spegne la scelta. Accendendola senza il permesso di sistema si
     * apre la schermata giusta: la preferenza e' gia' scritta, quindi al
     * ritorno il confine e' aperto senza altri passaggi.
     */
    fun setAllFiles(enabled: Boolean): String {
        prefs().edit().putBoolean(KEY_ALL_FILES, enabled).apply()
        if (!enabled) return state()
        if (Build.VERSION.SDK_INT < 30) {
            // Android 10 e sotto: il dialog dei permessi lo mostra solo
            // un'Activity, quindi la richiesta la fa `MainActivity` (che
            // registra il launcher). Se nessuna Activity e' viva la preferenza
            // resta scritta e il confine si apre al primo giro buono.
            if (!hasStoragePermission()) MainActivity.storagePermissionRequest?.invoke()
            return state()
        }
        val allowed = try {
            Environment.isExternalStorageManager()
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
        .put("mechanism", mechanism())
        .toString()

    private fun prefs() = context.getSharedPreferences("kira_home", Context.MODE_PRIVATE)

    companion object {
        private const val TAG = "KiraHomeFiles"
        private const val KEY_ALL_FILES = "allFiles"
    }
}
