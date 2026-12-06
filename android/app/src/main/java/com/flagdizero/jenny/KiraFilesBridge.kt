package com.flagdizero.jenny

import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import androidx.annotation.RequiresApi
import java.io.File

/**
 * La cartella che l'utente vede: `Download/Kira`.
 *
 * Il workspace di Jenny resta privato — è la base delle sue istantanee, del
 * backup e del confine dei tool — e questo è il contrario: una **copia** di quel
 * che l'utente chiede di avere in mano, messa dove la trova il gestore file.
 *
 * Su Android 10+ la copia passa da `MediaStore`, quindi **senza chiedere nessun
 * permesso di archiviazione**: è il sistema che scrive nella cartella pubblica.
 * Sotto Android 10 la stessa cosa richiederebbe WRITE_EXTERNAL_STORAGE, che
 * questa app non dichiara: lì la funzione risponde che non è disponibile invece
 * di allargare i permessi per un caso che il telefono di casa non ha.
 */
class KiraFilesBridge(private val context: Context) {

    fun folder(): String = "Download/$FOLDER"

    fun available(): String = if (Build.VERSION.SDK_INT >= 29) "on" else "off"

    /**
     * Copia un file del workspace nella cartella visibile. [path] è un percorso
     * assoluto; [name] il nome con cui deve comparire (vuoto = quello del file).
     * Torna una frase per il modello: dove è finito e quanto pesa.
     */
    fun export(path: String, name: String): String {
        val src = File(path)
        if (!src.isFile) return "Error: no file at that path."
        val display = (name.ifBlank { src.name }).substringAfterLast('/')
        val mime = guessMime(display)
        return if (Build.VERSION.SDK_INT >= 29) exportViaMediaStore(src, display, mime) else exportLegacy(src, display)
    }

    @RequiresApi(29)
    private fun exportViaMediaStore(src: File, display: String, mime: String): String {
        val values = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, display)
            put(MediaStore.MediaColumns.MIME_TYPE, mime)
            put(MediaStore.MediaColumns.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/$FOLDER")
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val resolver = context.contentResolver
        val inserted: Uri? = try {
            resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
        } catch (e: Exception) {
            null
        }
        val uri: Uri = inserted ?: return "Error: the phone refused a file in ${folder()}."
        return try {
            resolver.openOutputStream(uri)?.use { out -> src.inputStream().use { it.copyTo(out) } }
                ?: return "Error: could not write into ${folder()}."
            values.clear()
            values.put(MediaStore.MediaColumns.IS_PENDING, 0)
            resolver.update(uri, values, null, null)
            "Saved to ${folder()}/$display (${src.length()} bytes). The user can open it in any file manager."
        } catch (e: Exception) {
            try { resolver.delete(uri, null, null) } catch (_: Exception) { }
            "Error: could not write into ${folder()}: ${e.javaClass.simpleName}"
        }
    }

    private fun exportLegacy(src: File, display: String): String {
        return try {
            val dir = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), FOLDER)
            if (!dir.isDirectory && !dir.mkdirs()) return "Error: cannot create ${folder()} on this Android version."
            val target = File(dir, display)
            src.inputStream().use { i -> target.outputStream().use { o -> i.copyTo(o) } }
            "Saved to ${folder()}/$display (${src.length()} bytes)."
        } catch (e: Exception) {
            "Error: this Android version needs a storage permission the app does not ask for (${e.javaClass.simpleName})."
        }
    }

    /** Apre l'app File/Download di sistema sulla cartella. */
    fun openDownloads(): String {
        val i = Intent(android.app.DownloadManager.ACTION_VIEW_DOWNLOADS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        return try {
            context.startActivity(i)
            "Opened the phone's Downloads screen. The folder is ${folder()}."
        } catch (e: Exception) {
            "Could not open the file manager (${e.javaClass.simpleName}). The folder is ${folder()}."
        }
    }

    private fun guessMime(name: String): String {
        val ext = name.substringAfterLast('.', "").lowercase()
        return when (ext) {
            "pdf" -> "application/pdf"
            "png" -> "image/png"
            "jpg", "jpeg" -> "image/jpeg"
            "webp" -> "image/webp"
            "gif" -> "image/gif"
            "txt", "md" -> "text/plain"
            "json" -> "application/json"
            "csv" -> "text/csv"
            "zip" -> "application/zip"
            "mp3" -> "audio/mpeg"
            "mp4" -> "video/mp4"
            "apk" -> "application/vnd.android.package-archive"
            else -> "application/octet-stream"
        }
    }

    companion object {
        const val FOLDER = "Kira"
    }
}
