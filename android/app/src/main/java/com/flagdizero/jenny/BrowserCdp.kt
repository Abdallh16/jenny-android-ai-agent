package com.flagdizero.jenny

import android.net.LocalSocket
import android.net.LocalSocketAddress
import android.os.Process
import android.util.Log
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.io.OutputStream
import java.security.MessageDigest
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

/**
 * Il controllo della pagina per la via che usa Chrome stesso: il protocollo
 * DevTools, sul socket che la WebView di questa app apre per i suoi strumenti.
 *
 * Perche' esiste, in una riga: ogni passo del motore JS costava un giro sul
 * main thread, il trasporto di 42 KB di script e un'attesa fissa — dieci passi
 * per un pulsante, venticinque secondi. Il 08/12/2026 l'utente l'ha detto con
 * le sue parole: «حرام 25 ثانيه في زرار واحد».
 *
 * Perche' **funziona senza adb**: il socket `webview_devtools_remote_<pid>` e'
 * un socket unix astratto, e Chromium autentica ogni connessione col credenziale
 * del processo (`content/browser/android/devtools_auth.cc`): ammette root, la
 * shell e — parola del sorgente — «i processi firmati con la stessa chiave»,
 * cioe' questa app. Un'altra app non puo'. Qui siamo dentro l'app: si apre il
 * socket, si chiede `/json/list`, e si parla CDP sulla connessione.
 *
 * Perche' non basta `evaluateJavascript`: un `.click()` da script e' un evento
 * `isTrusted: false`, e i controlli di Google (AI Studio, Gemini) lo ignorano.
 * `Input.dispatchTouchEvent` entra nella pipeline di input del renderer: e' un
 * tocco vero, come un dito.
 */
class BrowserCdp(
    private val socketName: String = "webview_devtools_remote_" + Process.myPid(),
    private val log: (String) -> Unit = {},
) {
    private var socket: LocalSocket? = null
    private var input: InputStream? = null
    private var output: OutputStream? = null
    private val nextId = AtomicInteger(1)
    private val pending = ConcurrentHashMap<Int, CountDownLatch>()
    private val answers = ConcurrentHashMap<Int, String>()
    private var reader: Thread? = null

    @Volatile
    private var alive = false

    /** L'indirizzo della pagina che questa WebView sta mostrando, da `/json/list`. */
    var pageUrl: String = ""
        private set

    /** Il percorso websocket a cui siamo agganciati: serve a non riagganciarsi a caso. */
    @Volatile
    var path: String = ""
        private set

    fun isAlive(): Boolean = alive && socket?.isConnected == true

    /**
     * Apre il socket, chiede la lista dei target e si aggancia alla pagina.
     *
     * Torna "" se e' andata, altrimenti la ragione concreta: il socket non c'e'
     * (debugging non abilitato), nessun target, handshake rifiutato. Chi chiama
     * la riporta all'utente invece di ritentare alla cieca.
     */
    fun connect(timeoutMs: Long = 4000L): String = attach(pickPageSocket(listTargets(timeoutMs)), timeoutMs)

    /**
     * La lista dei target, come la da' Chromium: JSON, o `{"error": …}`.
     *
     * La scelta di **quale** pagina seguire non si fa qui: la fa il lato Python
     * (``choose_target``), che sa quale indirizzo sta mostrando il browser e la
     * puo' provare senza telefono. Il 09/12 questa funzione prendeva il primo
     * target della lista, e su un telefono dove c'e' anche l'interfaccia di Kira
     * (``127.0.0.1:18790``) seguiva quella: le fotografie leggevano la sua
     * schermata e i tocchi non arrivavano mai alla pagina.
     */
    fun listTargets(timeoutMs: Long = 4000L): String = try {
        httpGet("/json/list", timeoutMs)
    } catch (e: Exception) {
        errorJson("the devtools socket is not there: ${e.javaClass.simpleName}: ${e.message}")
    }

    /** Si aggancia al percorso websocket scelto. Vuoto se e' andata. */
    fun attach(wsPath: String?, timeoutMs: Long = 4000L): String {
        close()
        if (wsPath.isNullOrBlank()) return "no page target was chosen on the devtools socket"
        return try {
            openWebSocket(wsPath, timeoutMs)
        } catch (e: Exception) {
            "the devtools websocket would not open: ${e.javaClass.simpleName}: ${e.message}"
        }
    }

    /** Una chiamata CDP: torna il `result` in JSON, o `{"error": …}`. */
    fun call(method: String, paramsJson: String, timeoutMs: Long): String {
        val id = nextId.getAndIncrement()
        val payload = JSONObject()
            .put("id", id)
            .put("method", method)
            .put("params", if (paramsJson.isBlank()) JSONObject() else JSONObject(paramsJson))
            .toString()
        val latch = CountDownLatch(1)
        pending[id] = latch
        if (!sendText(payload)) {
            pending.remove(id)
            return errorJson("the devtools connection is closed")
        }
        if (!latch.await(timeoutMs, TimeUnit.MILLISECONDS)) {
            pending.remove(id)
            answers.remove(id)
            return errorJson("$method did not answer within ${timeoutMs}ms")
        }
        pending.remove(id)
        return answers.remove(id) ?: errorJson("$method answered with nothing")
    }

    /**
     * Piu' chiamate in **un solo giro**: si scrivono tutte e si aspettano tutte.
     *
     * E' la ragione per cui il protocollo batte il motore JS: guardare dove sta
     * un elemento, controllare cosa c'e' sopra e toccarlo sono tre comandi, ma
     * un solo viaggio di rete.
     */
    fun batch(callsJson: String, timeoutMs: Long): String {
        val calls = try {
            org.json.JSONArray(callsJson)
        } catch (e: Exception) {
            return errorJson("batch is not a JSON array: ${e.message}")
        }
        val ids = ArrayList<Int>(calls.length())
        val payloads = ArrayList<String>(calls.length())
        for (i in 0 until calls.length()) {
            val call = calls.optJSONObject(i) ?: continue
            val id = nextId.getAndIncrement()
            ids.add(id)
            pending[id] = CountDownLatch(1)
            payloads.add(
                JSONObject()
                    .put("id", id)
                    .put("method", call.optString("method"))
                    .put("params", call.optJSONObject("params") ?: JSONObject())
                    .toString(),
            )
        }
        if (ids.isEmpty()) return errorJson("batch had no calls")
        // Un messaggio CDP per frame WebSocket: Chromium legge il testo di un
        // frame come UN documento JSON, e piu' oggetti separati da un a-capo
        // non lo sono. Prima partivano tutti in un frame solo; ora uno ciascuno,
        // di fila, e le risposte si aspettano insieme.
        for (payload in payloads) {
            if (!sendText(payload)) {
                ids.forEach { pending.remove(it) }
                return errorJson("the devtools connection is closed")
            }
        }
        val deadline = System.currentTimeMillis() + timeoutMs
        val out = StringBuilder("[")
        ids.forEachIndexed { index, id ->
            val latch = pending[id]
            val left = (deadline - System.currentTimeMillis()).coerceAtLeast(1L)
            val ok = latch != null && latch.await(left, TimeUnit.MILLISECONDS)
            pending.remove(id)
            val answer = answers.remove(id)
            if (index > 0) out.append(',')
            out.append(
                if (ok && answer != null) answer
                else errorJson("call $id did not answer within ${timeoutMs}ms"),
            )
        }
        return out.append(']').toString()
    }

    fun close() {
        alive = false
        try {
            socket?.close()
        } catch (e: Exception) {
            Log.d(TAG, "close: ${e.message}")
        }
        socket = null
        input = null
        output = null
        pending.clear()
        answers.clear()
    }

    // ------------------------------------------------------------- trasporto

    private fun open(name: String, timeoutMs: Long): LocalSocket {
        val local = LocalSocket()
        local.connect(LocalSocketAddress(name, LocalSocketAddress.Namespace.ABSTRACT))
        local.soTimeout = timeoutMs.toInt()
        return local
    }

    /** `GET /json/list` sul socket dei devtools: parla HTTP semplice. */
    private fun httpGet(path: String, timeoutMs: Long): String {
        val local = open(socketName, timeoutMs)
        try {
            // Non si chiude lo stream di uscita: su LocalSocket chiude l'intero
            // socket, e la risposta non si legge piu'. Si chiude in `finally`.
            val out = local.outputStream
            out.write(
                ("GET $path HTTP/1.1\r\n" +
                    "Host: localhost\r\n" +
                    "Accept: application/json\r\n" +
                    "Connection: close\r\n\r\n").toByteArray()
            )
            out.flush()
            return readAll(local.inputStream, timeoutMs)
        } finally {
            try {
                local.close()
            } catch (e: Exception) {
                Log.d(TAG, "httpGet close: ${e.message}")
            }
        }
    }

    private fun readAll(stream: InputStream, timeoutMs: Long): String {
        val buffer = ByteArray(8192)
        val body = ByteArrayOutputStream()
        val deadline = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < deadline) {
            val read = try {
                stream.read(buffer)
            } catch (e: Exception) {
                break
            }
            if (read <= 0) break
            body.write(buffer, 0, read)
        }
        val text = body.toString("UTF-8")
        val split = text.indexOf("\r\n\r\n")
        return if (split >= 0) text.substring(split + 4) else text
    }

    /** Il percorso della WebSocket della pagina: `ws://host/devtools/page/<id>`. */
    private fun pickPageSocket(listing: String): String? {
        val array = org.json.JSONArray(listing)
        for (i in 0 until array.length()) {
            val target = array.optJSONObject(i) ?: continue
            val ws = target.optString("webSocketDebuggerUrl")
            if (ws.isBlank()) continue
            pageUrl = target.optString("url")
            return ws.substringAfter("://").substringAfter('/', "")
                .let { if (it.isEmpty()) null else "/$it" }
        }
        return null
    }

    private fun openWebSocket(path: String, timeoutMs: Long): String {
        val local = open(socketName, timeoutMs)
        val key = base64(ByteArray(16).also { java.security.SecureRandom().nextBytes(it) })
        val request = "GET $path HTTP/1.1\r\n" +
            "Host: localhost\r\n" +
            "Upgrade: websocket\r\n" +
            "Connection: Upgrade\r\n" +
            "Sec-WebSocket-Key: $key\r\n" +
            "Sec-WebSocket-Version: 13\r\n\r\n"
        val inStream = local.inputStream
        val outStream = local.outputStream
        outStream.write(request.toByteArray())
        outStream.flush()
        val head = readHeaders(inStream)
        if (!head.startsWith("HTTP/1.1 101")) {
            log("cdp handshake refused head=${headOf(head)}")
            local.close()
            return "the devtools websocket refused the handshake: ${head.take(120)}"
        }
        // L'attesa breve serviva alla stretta di mano. Il lettore resta fermo su
        // `read()` finche' arriva un frame: con quel timeout, dopo quattro secondi
        // di quiete lanciava SocketTimeoutException e chiudeva la connessione.
        local.soTimeout = 0
        this.path = path
        socket = local
        input = inStream
        output = outStream
        alive = true
        reader = Thread({ readLoop() }, "kira-cdp-reader").also { it.isDaemon = true; it.start() }
        return ""
    }

    private fun readHeaders(stream: InputStream): String {
        val text = StringBuilder()
        var last4 = ""
        while (true) {
            val b = stream.read()
            if (b < 0) break
            text.append(b.toChar())
            last4 = (last4 + b.toChar()).takeLast(4)
            if (last4 == "\r\n\r\n") break
        }
        return text.toString()
    }

    private fun readLoop() {
        try {
            while (alive) {
                val message = readFrame() ?: break
                dispatch(message)
            }
        } catch (e: Exception) {
            Log.d(TAG, "reader stopped: ${e.message}")
            log("cdp reader stopped: ${e.javaClass.simpleName}: ${e.message}")
        }
        alive = false
    }

    private fun dispatch(message: String) {
        val json = try {
            JSONObject(message)
        } catch (e: Exception) {
            log("cdp frame not JSON len=${message.length} head=${headOf(message)}")
            return
        }
        val id = json.optInt("id", -1)
        if (id < 0) return // un evento: qui non servono, le attese sono a condizione
        val result = json.optJSONObject("result")
        answers[id] = when {
            result != null -> result.toString()
            json.has("error") -> errorJson(json.optJSONObject("error")?.optString("message") ?: "error")
            else -> "{}"
        }
        pending[id]?.countDown()
    }

    private fun sendText(text: String): Boolean {
        val out = output ?: return false
        return try {
            writeFrame(out, text.toByteArray(Charsets.UTF_8), opcode = 0x1)
            true
        } catch (e: Exception) {
            alive = false
            false
        }
    }

    private fun writeFrame(out: OutputStream, payload: ByteArray, opcode: Int) {
        val header = ByteArrayOutputStream()
        header.write(0x80 or opcode)
        val mask = ByteArray(4).also { java.security.SecureRandom().nextBytes(it) }
        when {
            payload.size < 126 -> header.write(0x80 or payload.size)
            payload.size <= 0xFFFF -> {
                header.write(0x80 or 126)
                header.write(payload.size shr 8 and 0xFF)
                header.write(payload.size and 0xFF)
            }
            else -> {
                header.write(0x80 or 127)
                for (shift in intArrayOf(56, 48, 40, 32, 24, 16, 8, 0)) {
                    header.write(((payload.size.toLong() shr shift) and 0xFF).toInt())
                }
            }
        }
        header.write(mask)
        val masked = ByteArray(payload.size) { i -> (payload[i].toInt() xor mask[i % 4].toInt()).toByte() }
        synchronized(this) {
            out.write(header.toByteArray())
            out.write(masked)
            out.flush()
        }
    }

    /** Un messaggio completo (i frame frammentati si ricompongono). */
    private fun readFrame(): String? {
        val stream = input ?: return null
        val body = ByteArrayOutputStream()
        while (true) {
            val b0 = stream.read()
            if (b0 < 0) return null
            val b1 = stream.read()
            if (b1 < 0) return null
            val fin = (b0 and 0x80) != 0
            val opcode = b0 and 0x0F
            val masked = (b1 and 0x80) != 0
            var length = (b1 and 0x7F).toLong()
            if (length == 126L) {
                length = ((stream.read() shl 8) or stream.read()).toLong()
            } else if (length == 127L) {
                length = 0
                for (i in 0 until 8) length = (length shl 8) or stream.read().toLong()
            }
            val mask = if (masked) ByteArray(4).also { stream.read(it) } else null
            val data = ByteArray(length.toInt())
            var offset = 0
            while (offset < data.size) {
                val read = stream.read(data, offset, data.size - offset)
                if (read <= 0) return null
                offset += read
            }
            if (mask != null) {
                for (i in data.indices) data[i] = (data[i].toInt() xor mask[i % 4].toInt()).toByte()
            }
            when (opcode) {
                0x8 -> return null // close
                0x9 -> synchronized(this) { output?.let { writeFrame(it, data, opcode = 0xA) } }
                0xA -> {}
                else -> body.write(data)
            }
            if (fin) return body.toString("UTF-8")
        }
    }

    /** I primi byte di un frame, in testo e in esadecimale, per il registro. */
    private fun headOf(text: String): String {
        val bytes = text.toByteArray(Charsets.UTF_8).take(48)
        val hex = bytes.joinToString(" ") { "%02x".format(it) }
        val txt = String(bytes.toByteArray(), Charsets.UTF_8)
            .replace(Regex("[^\\x20-\\x7E]"), ".")
        return "\"$txt\" [$hex]"
    }

    private fun base64(bytes: ByteArray): String =
        android.util.Base64.encodeToString(bytes, android.util.Base64.NO_WRAP)

    companion object {
        private const val TAG = "KiraCdp"

        fun errorJson(message: String): String =
            JSONObject().put("error", message).toString()

        /** Vero quando la WebView di questa app ha davvero aperto il socket. */
        fun available(): Boolean = try {
            LocalSocket().use { probe ->
                probe.connect(
                    LocalSocketAddress(
                        "webview_devtools_remote_" + Process.myPid(),
                        LocalSocketAddress.Namespace.ABSTRACT,
                    ),
                )
                true
            }
        } catch (e: Exception) {
            false
        }

        /** L'impronta SHA-1 della chiave, per chi vuole controllare l'handshake. */
        fun fingerprint(key: String): String =
            MessageDigest.getInstance("SHA-1").digest(key.toByteArray())
                .joinToString("") { "%02x".format(it) }
    }
}
