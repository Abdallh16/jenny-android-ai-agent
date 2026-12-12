package com.flagdizero.jenny

import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.webkit.WebView
import android.webkit.WebViewClient
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.atomic.AtomicBoolean

/**
 * La misura, e nient'altro.
 *
 * Perche' esiste: il 10/12/2026 il motore della pagina e' stato buttato via tre
 * volte subito dopo un aggancio riuscito, e nessuno sapeva se sul suo telefono
 * il canale di controllo della WebView funzionasse davvero o no. Prima di
 * riscrivere un motore si misura quello che c'e': una pagina vera, i comandi che
 * contano (leggere, fotografare, trovare un elemento, sapere dove sta, toccarlo)
 * e il tempo di ognuno, scritti in `kira-log.txt`.
 *
 * Il 12/12/2026 la prima misura ha detto tre cose, e questa seconda misura le
 * prova una per una:
 *
 * 1. **L'aggancio risponde.** La riga dell'aggancio porta l'indirizzo della
 *    pagina: senza, un successo e un silenzio si leggono uguali.
 * 2. **La pagina e' pronta prima di essere letta.** Il frame si aspetta fino a
 *    ``complete``: la prima misura ha letto ``about:blank`` e ha dato la colpa
 *    alle coordinate.
 * 3. **Il tocco cade sull'elemento.** La scatola si chiede **nel viewport**
 *    (``getBoundingClientRect``) dopo aver portato l'elemento in vista, e prima
 *    di toccare si guarda cosa c'e' in quel punto. La prima misura ha toccato
 *    ``y=1377`` su uno schermo alto 915: coordinate del documento, fuori schermo.
 *
 * Cosa **non** fa: non tocca il motore, non cambia il browser dell'agente, non
 * decide niente. Apre una WebView sua, misura, si chiude. Gira una volta per
 * versione dell'app e solo quando l'app va in primo piano.
 */
object CdpProbe {
    private const val TAG = "CdpProbe"
    private const val PREFS_KEY = "cdp_probe_version"
    private const val DELAY_MS = 5_000L
    private const val PAGE = "https://example.com/"
    private const val WATCHDOG_MS = 25_000L

    private const val EVAL =
        """{"expression":"document.title + '|' + location.href","returnByValue":true}"""

    private const val STATE =
        """{"expression":"document.readyState + '|' + location.href","returnByValue":true}"""

    /** La fotografia che l'agente usa davvero, ridotta a un numero. */
    private const val SNAPSHOT =
        """{"expression":"(function(){var e=document.querySelectorAll('a,button,input,textarea,""" +
            """select,[role=button],[role=link]');var t=document.body?document.body.innerText:'';""" +
            """return e.length+'|'+t.length+'|'+document.title;}())","returnByValue":true}"""

    /**
     * Dove sta l'elemento **sullo schermo**, non nel documento.
     *
     * ``scrollIntoView`` prima: un elemento sotto la piega non e' toccabile, e
     * le coordinate del documento (quelle del box model) su uno schermo piu'
     * corto cadono fuori.
     */
    private const val RECT =
        """{"expression":"(function(){var el=document.querySelector('a');""" +
            """if(!el)return JSON.stringify({x:-1,y:-1,why:'no link'});""" +
            """el.scrollIntoView({block:'center',inline:'center'});""" +
            """var r=el.getBoundingClientRect();""" +
            """return JSON.stringify({x:Math.round(r.left+r.width/2),""" +
            """y:Math.round(r.top+r.height/2),w:Math.round(r.width),""" +
            """h:Math.round(r.height),vw:window.innerWidth,vh:window.innerHeight});}())",""" +
            """"returnByValue":true}"""

    fun scheduleOnce(context: Context) {
        val app = context.applicationContext
        val version = versionCode(app)
        val prefs = JennyPrefs.of(app)
        if (prefs.getInt(PREFS_KEY, -1) == version) return
        // Segnata subito: se il telefono chiude il processo a meta' misura, il
        // prossimo avvio non la ripete all'infinito.
        prefs.edit().putInt(PREFS_KEY, version).apply()
        Handler(Looper.getMainLooper()).postDelayed({
            try {
                start(app)
            } catch (e: Exception) {
                line(app, "could not start: ${e.javaClass.simpleName}: ${e.message}")
            }
        }, DELAY_MS)
    }

    private fun versionCode(context: Context): Int = try {
        val info = context.packageManager.getPackageInfo(context.packageName, 0)
        if (Build.VERSION.SDK_INT >= 28) {
            info.longVersionCode.toInt()
        } else {
            @Suppress("DEPRECATION")
            info.versionCode
        }
    } catch (e: Exception) {
        0
    }

    private fun line(context: Context, text: String) {
        KiraLog.write(context, "cdp-probe $text")
    }

    private fun start(context: Context) {
        KiraDevtools.enableOnce(context)
        val done = AtomicBoolean(false)
        val main = Handler(Looper.getMainLooper())
        val wv: WebView = HiddenWebView.create(context, TAG)
        line(context, "start ua=${wv.settings.userAgentString}")

        val launch: (String) -> Unit = { why ->
            if (done.compareAndSet(false, true)) {
                Thread({
                    try {
                        run(context, why)
                    } catch (e: Exception) {
                        line(context, "result=crash ${e.javaClass.simpleName}: ${e.message}")
                    } finally {
                        main.post {
                            try {
                                wv.destroy()
                            } catch (e: Exception) {
                                // niente: la WebView muore col processo comunque
                            }
                        }
                    }
                }, "kira-cdp-probe").start()
            }
        }

        wv.webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView?, url: String?) {
                line(context, "page finished url=${url ?: ""}")
                launch("page-finished")
            }
        }
        wv.loadUrl(PAGE)
        main.postDelayed({ launch("page-timeout") }, WATCHDOG_MS)
    }

    private fun run(context: Context, why: String) {
        val cdp = BrowserCdp(log = { l -> line(context, "bridge $l") })
        try {
            line(context, "socket available=${BrowserCdp.available()} reason=$why")

            var t0 = System.currentTimeMillis()
            val listing = cdp.listTargets(5_000L)
            line(
                context,
                "step=targets ms=${System.currentTimeMillis() - t0} answer=${head(listing, 500)}",
            )

            val path = pick(listing)
            line(context, "step=pick path=${path ?: "none"}")

            t0 = System.currentTimeMillis()
            val attached = cdp.attach(path, 6_000L)
            val page = cdp.pageUrl
            line(
                context,
                "step=attach ms=${System.currentTimeMillis() - t0} ok=${attached.isEmpty()} " +
                    "page=${page.ifEmpty { "(none)" }} answer=${head(attached, 200)}",
            )
            if (attached.isNotEmpty()) {
                line(context, "result=fail at=attach")
                return
            }
            if (page.isEmpty()) line(context, "note=attach-answer-has-no-page-url")

            t0 = System.currentTimeMillis()
            val version = cdp.call("Browser.getVersion", "{}", 8_000L)
            line(
                context,
                "step=version ms=${System.currentTimeMillis() - t0} answer=${head(version, 200)}",
            )

            // La WebView di questa misura non e' attaccata a nessuna finestra:
            // senza una misura dichiarata la pagina non ha un viewport e le
            // coordinate degli elementi non vorrebbero dire niente.
            t0 = System.currentTimeMillis()
            val metrics = cdp.call(
                "Emulation.setDeviceMetricsOverride",
                """{"width":412,"height":915,"deviceScaleFactor":2.0,"mobile":true}""",
                8_000L,
            )
            line(
                context,
                "step=metrics ms=${System.currentTimeMillis() - t0} answer=${head(metrics, 160)}",
            )

            if (href(cdp) != PAGE) {
                t0 = System.currentTimeMillis()
                val navigated = cdp.call("Page.navigate", """{"url":"$PAGE"}""", 10_000L)
                // ``net::ERR_ABORTED`` qui non e' un guasto: il frame sta gia'
                // andando dove serve. Si aspetta lui, invece di dichiarare
                // morto il canale.
                line(
                    context,
                    "step=navigate ms=${System.currentTimeMillis() - t0} " +
                        "answer=${head(navigated, 200)}",
                )
            } else {
                line(context, "step=navigate skipped=already-there")
            }

            // **La pagina deve essere pronta prima di leggerla.** Il 12/12 la
            // prima lettura e' arrivata su ``about:blank`` mentre il frame
            // stava ancora caricando: ogni passo dopo e' caduto con lei.
            t0 = System.currentTimeMillis()
            val ready = waitReady(cdp, PAGE, 12_000L)
            line(
                context,
                "step=ready ms=${System.currentTimeMillis() - t0} ok=$ready href=${href(cdp)}",
            )
            if (!ready) {
                line(context, "result=fail at=ready")
                return
            }

            t0 = System.currentTimeMillis()
            val first = cdp.call("Runtime.evaluate", EVAL, 8_000L)
            val before = valueOf(first)
            line(
                context,
                "step=evaluate ms=${System.currentTimeMillis() - t0} answer=${head(first, 300)}",
            )
            if (before.isEmpty()) {
                line(context, "result=fail at=evaluate")
                return
            }

            t0 = System.currentTimeMillis()
            val snap = cdp.call("Runtime.evaluate", SNAPSHOT, 8_000L)
            val chars = snapshotChars(snap)
            line(context, "step=snapshot ms=${System.currentTimeMillis() - t0} chars=$chars")
            if (chars <= 0) {
                line(context, "result=fail at=snapshot")
                return
            }

            t0 = System.currentTimeMillis()
            val rect = cdp.call("Runtime.evaluate", RECT, 8_000L)
            val x = intOf(rect, "x")
            val y = intOf(rect, "y")
            line(
                context,
                "step=rect ms=${System.currentTimeMillis() - t0} x=$x y=$y " +
                    "answer=${head(rect, 200)}",
            )
            if (x < 0 || y < 0) {
                line(context, "result=fail at=coordinates")
                return
            }

            val hit = hitTest(cdp, x, y)
            line(context, "step=hit at=$x,$y answer=${head(hit, 200)}")
            if (!hit.contains("\"link\":true")) {
                line(context, "result=fail at=hit")
                return
            }

            t0 = System.currentTimeMillis()
            val point = """[{"x":$x,"y":$y,"radiusX":4,"radiusY":4,"force":1}]"""
            val down = cdp.call(
                "Input.dispatchTouchEvent",
                """{"type":"touchStart","touchPoints":$point}""",
                8_000L,
            )
            Thread.sleep(60)
            val up = cdp.call(
                "Input.dispatchTouchEvent",
                """{"type":"touchEnd","touchPoints":$point}""",
                8_000L,
            )
            line(
                context,
                "step=touch ms=${System.currentTimeMillis() - t0} at=$x,$y " +
                    "down=${head(down, 120)} up=${head(up, 120)}",
            )

            val moved = waitHref(cdp, PAGE, 4_000L)
            val after = valueOf(cdp.call("Runtime.evaluate", EVAL, 8_000L))
            line(context, "step=after before=${head(before, 160)} after=${head(after, 160)}")
            line(
                context,
                if (moved) "result=ok navigated=true" else "result=touch-no-navigation",
            )
        } finally {
            try {
                cdp.close()
            } catch (e: Exception) {
                // niente: la connessione cade col processo
            }
        }
    }

    /** L'indirizzo della pagina, o "" se la lettura non risponde. */
    private fun href(cdp: BrowserCdp): String {
        val answer = valueOf(cdp.call("Runtime.evaluate", EVAL, 6_000L))
        return answer.substringAfter('|', "")
    }

    /** Aspetta che il frame sia **davvero** finito, invece di dormire. */
    private fun waitReady(cdp: BrowserCdp, want: String, timeoutMs: Long): Boolean {
        val deadline = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < deadline) {
            val state = valueOf(cdp.call("Runtime.evaluate", STATE, 6_000L))
            val ready = state.substringBefore('|')
            val at = state.substringAfter('|', "")
            if (ready == "complete" && (at == want || at.startsWith("$want"))) return true
            Thread.sleep(250)
        }
        return false
    }

    /** Aspetta che un tocco abbia portato la pagina altrove. */
    private fun waitHref(cdp: BrowserCdp, from: String, timeoutMs: Long): Boolean {
        val deadline = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < deadline) {
            val at = href(cdp)
            if (at.isNotEmpty() && at != from) return true
            Thread.sleep(250)
        }
        return false
    }

    /** Cosa c'e' davvero in quel punto, e se e' dentro un link. */
    private fun hitTest(cdp: BrowserCdp, x: Int, y: Int): String {
        val js =
            """{"expression":"(function(){var e=document.elementFromPoint($x,$y);""" +
                """if(!e)return JSON.stringify({none:true});""" +
                """var a=e.closest?e.closest('a'):null;""" +
                """return JSON.stringify({tag:e.tagName.toLowerCase(),link:!!a});}())",""" +
                """"returnByValue":true}"""
        return valueOf(cdp.call("Runtime.evaluate", js, 6_000L))
    }

    /** Quanti elementi e quanta prosa vede la fotografia: zero vuol dire vuota. */
    private fun snapshotChars(answer: String): Int = try {
        val raw = JSONObject(answer).optJSONObject("result")?.optString("value") ?: ""
        val elements = raw.substringBefore('|').toIntOrNull() ?: 0
        val chars = raw.split('|').getOrNull(1)?.toIntOrNull() ?: 0
        elements + chars
    } catch (e: Exception) {
        0
    }

    /** Un intero da una risposta che torna JSON dentro ``result.value``. */
    private fun intOf(answer: String, key: String): Int = try {
        val raw = JSONObject(answer).optJSONObject("result")?.optString("value") ?: ""
        JSONObject(raw).optInt(key, -1)
    } catch (e: Exception) {
        -1
    }

    /** Il percorso websocket della pagina di prova, o il primo che c'e'. */
    private fun pick(listing: String): String? = try {
        val array = JSONArray(listing)
        var first: String? = null
        var chosen: String? = null
        for (i in 0 until array.length()) {
            val target = array.optJSONObject(i) ?: continue
            val ws = target.optString("webSocketDebuggerUrl")
            if (ws.isBlank()) continue
            val path = ws.substringAfter("://").substringAfter('/')
                .let { if (it.isEmpty()) null else "/$it" }
            if (path == null) continue
            if (first == null) first = path
            val url = target.optString("url")
            if (url.startsWith("https://example.com") || url.startsWith("http://example.com")) {
                chosen = path
                break
            }
        }
        chosen ?: first
    } catch (e: Exception) {
        null
    }

    private fun valueOf(answer: String): String = try {
        JSONObject(answer).optJSONObject("result")?.optString("value") ?: ""
    } catch (e: Exception) {
        ""
    }

    private fun head(text: String, max: Int): String =
        if (text.length <= max) text else text.substring(0, max) + "..."
}
