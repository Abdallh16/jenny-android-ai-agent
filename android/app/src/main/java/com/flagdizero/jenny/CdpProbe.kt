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
 * volte subito dopo un aggancio riuscito, e nessuno sa se sul suo telefono il
 * canale di controllo della WebView funzioni davvero o no. Prima di riscrivere
 * un motore si misura quello che c'e': una pagina vera, i quattro comandi che
 * contano (leggere, trovare un elemento, sapere dove sta, toccarlo) e il tempo
 * di ognuno, scritti in `kira-log.txt`.
 *
 * Cosa **non** fa: non tocca il motore, non cambia il browser dell'agente, non
 * decide niente. Apre una WebView sua, misura, si chiude. Gira una volta per
 * versione dell'app e solo quando l'app va in primo piano, cosi' non costa
 * niente a chi non apre Kira.
 */
object CdpProbe {
    private const val TAG = "CdpProbe"
    private const val PREFS_KEY = "cdp_probe_version"
    private const val DELAY_MS = 5_000L
    private const val PAGE = "https://example.com/"
    private const val WATCHDOG_MS = 25_000L

    private val EVAL =
        """{"expression":"document.title + '|' + location.href","returnByValue":true}"""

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
            line(context, "step=targets ms=${System.currentTimeMillis() - t0} answer=${head(listing, 500)}")

            val path = pick(listing)
            line(context, "step=pick path=${path ?: "none"}")

            t0 = System.currentTimeMillis()
            val attached = cdp.attach(path, 6_000L)
            line(
                context,
                "step=attach ms=${System.currentTimeMillis() - t0} ok=${attached.isEmpty()} " +
                    "answer=${head(attached, 200)}",
            )
            if (attached.isNotEmpty()) {
                line(context, "result=fail at=attach")
                return
            }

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

            t0 = System.currentTimeMillis()
            val navigated = cdp.call("Page.navigate", """{"url":"$PAGE"}""", 10_000L)
            line(
                context,
                "step=navigate ms=${System.currentTimeMillis() - t0} answer=${head(navigated, 200)}",
            )
            Thread.sleep(2_500)

            t0 = System.currentTimeMillis()
            val first = cdp.call("Runtime.evaluate", EVAL, 8_000L)
            line(
                context,
                "step=evaluate ms=${System.currentTimeMillis() - t0} answer=${head(first, 300)}",
            )
            val before = valueOf(first)

            t0 = System.currentTimeMillis()
            val doc = cdp.call("DOM.getDocument", """{"depth":1}""", 8_000L)
            val root = try {
                JSONObject(doc).optJSONObject("root")?.optInt("nodeId", 0) ?: 0
            } catch (e: Exception) {
                0
            }
            line(context, "step=getDocument ms=${System.currentTimeMillis() - t0} root=$root answer=${head(doc, 160)}")

            var node = 0
            if (root > 0) {
                t0 = System.currentTimeMillis()
                val query = cdp.call("DOM.querySelector", """{"nodeId":$root,"selector":"a"}""", 8_000L)
                node = try {
                    JSONObject(query).optInt("nodeId", 0)
                } catch (e: Exception) {
                    0
                }
                line(
                    context,
                    "step=querySelector ms=${System.currentTimeMillis() - t0} node=$node " +
                        "answer=${head(query, 160)}",
                )
            }

            var x = -1.0
            var y = -1.0
            if (node > 0) {
                t0 = System.currentTimeMillis()
                val box = cdp.call("DOM.getBoxModel", """{"nodeId":$node}""", 8_000L)
                val quad = try {
                    JSONObject(box).optJSONObject("model")?.optJSONArray("content")
                } catch (e: Exception) {
                    null
                }
                if (quad != null && quad.length() >= 8) {
                    x = (quad.optDouble(0) + quad.optDouble(2) + quad.optDouble(4) + quad.optDouble(6)) / 4.0
                    y = (quad.optDouble(1) + quad.optDouble(3) + quad.optDouble(5) + quad.optDouble(7)) / 4.0
                }
                line(
                    context,
                    "step=getBoxModel ms=${System.currentTimeMillis() - t0} x=$x y=$y " +
                        "answer=${head(box, 200)}",
                )
            }

            if (x < 0.0 || y < 0.0) {
                line(context, "result=fail at=coordinates")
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

            Thread.sleep(2_500)
            val after = valueOf(cdp.call("Runtime.evaluate", EVAL, 8_000L))
            line(context, "step=after before=${head(before, 160)} after=${head(after, 160)}")
            line(
                context,
                if (before.isNotEmpty() && before != after) {
                    "result=ok navigated=true"
                } else {
                    "result=touch-no-navigation"
                },
            )
        } finally {
            try {
                cdp.close()
            } catch (e: Exception) {
                // niente: la connessione cade col processo
            }
        }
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
