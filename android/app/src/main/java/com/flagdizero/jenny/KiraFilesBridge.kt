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

    /** Le foto non stanno in Download: la galleria guarda `Pictures`. */
    fun photosFolder(): String = "Pictures/$FOLDER"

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
        // Un'immagine in `Download/` e' un file che il gestore file trova e la
        // **galleria no**: l'utente la cerca fra le foto, non la trova, e
        // conclude che il salvataggio non e' riuscito (detto l'08/12/2026, ed e'
        // la ragione per cui `save_image` esiste). Le foto vanno dove Android
        // tiene le foto, che e' anche dove il media scan le indicizza.
        val image = mime.startsWith("image/")
        return if (Build.VERSION.SDK_INT >= 29) exportViaMediaStore(src, display, mime, image)
        else exportLegacy(src, display, mime)
    }

    @RequiresApi(29)
    private fun exportViaMediaStore(src: File, display: String, mime: String, image: Boolean): String {
        val collection = if (image) MediaStore.Images.Media.EXTERNAL_CONTENT_URI
        else MediaStore.Downloads.EXTERNAL_CONTENT_URI
        val where = if (image) photosFolder() else folder()
        val relative = if (image) "${Environment.DIRECTORY_PICTURES}/$FOLDER"
        else "${Environment.DIRECTORY_DOWNLOADS}/$FOLDER"
        val values = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, display)
            put(MediaStore.MediaColumns.MIME_TYPE, mime)
            put(MediaStore.MediaColumns.RELATIVE_PATH, relative)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val resolver = context.contentResolver
        val inserted: Uri? = try {
            resolver.insert(collection, values)
        } catch (e: Exception) {
            null
        }
        val uri: Uri = inserted ?: return "Error: the phone refused a file in $where."
        return try {
            resolver.openOutputStream(uri)?.use { out -> src.inputStream().use { it.copyTo(out) } }
                ?: return "Error: could not write into ${folder()}."
            values.clear()
            values.put(MediaStore.MediaColumns.IS_PENDING, 0)
            resolver.update(uri, values, null, null)
            "Saved to $where/$display (${src.length()} bytes). The user can open it in any file manager."
        } catch (e: Exception) {
            try { resolver.delete(uri, null, null) } catch (_: Exception) { }
            "Error: could not write into ${folder()}: ${e.javaClass.simpleName}"
        }
    }

    private fun exportLegacy(src: File, display: String, mime: String): String {
        return try {
            val base = if (mime.startsWith("image/")) Environment.DIRECTORY_PICTURES
            else Environment.DIRECTORY_DOWNLOADS
            val dir = File(Environment.getExternalStoragePublicDirectory(base), FOLDER)
            if (!dir.isDirectory && !dir.mkdirs()) return "Error: cannot create ${folder()} on this Android version."
            val target = File(dir, display)
            src.inputStream().use { i -> target.outputStream().use { o -> i.copyTo(o) } }
            // Sotto Android 10 un file scritto cosi' non e' indicizzato: senza
            // il media scan la galleria non lo vede, che e' lo stesso difetto.
            try {
                android.media.MediaScannerConnection.scanFile(
                    context, arrayOf(target.absolutePath), arrayOf(mime), null,
                )
            } catch (_: Exception) {
            }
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
