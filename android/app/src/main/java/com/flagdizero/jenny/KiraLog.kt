package com.flagdizero.jenny

import android.content.Context
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Il registro che l'utente puo' condividere senza PC e senza adb.
 *
 * Sta in `filesDir/workspace/kira-log.txt`: la cartella che la schermata dei
 * file di Kira gia' mostra, con il suo gesto «condividi». Una riga per fatto
 * (quale motore ha girato, perche' una strada e' caduta, i primi byte di un
 * frame illeggibile). I tempi restano qui dentro: non compaiono mai nella UI.
 */
object KiraLog {
    const val NAME = "kira-log.txt"
    private const val MAX_BYTES = 256 * 1024L
    private const val KEEP_BYTES = 96 * 1024
    private val lock = Any()

    fun file(context: Context): File =
        File(File(context.filesDir, "workspace").also { it.mkdirs() }, NAME)

    fun write(context: Context, line: String) {
        try {
            synchronized(lock) {
                val f = file(context)
                if (f.length() > MAX_BYTES) {
                    val tail = f.readBytes().takeLast(KEEP_BYTES).toByteArray()
                    f.writeBytes(tail)
                }
                val stamp = SimpleDateFormat("yyyy-MM-dd HH:mm:ss.SSS", Locale.US).format(Date())
                f.appendText("$stamp $line\n")
            }
        } catch (e: Exception) {
            android.util.Log.d("KiraLog", "log write failed: ${e.javaClass.simpleName}")
        }
    }
}
