package com.flagdizero.jenny

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.webkit.JavascriptInterface
import android.webkit.RenderProcessGoneDetail
import android.webkit.ServiceWorkerClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.webkit.Profile
import androidx.webkit.ProfileStore
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import java.io.ByteArrayInputStream
import java.io.File
import java.net.Inet4Address
import java.net.Inet6Address
import java.net.InetAddress
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.Callable
import java.util.concurrent.CountDownLatch
import java.util.concurrent.ThreadPoolExecutor
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicLong
import java.util.concurrent.atomic.AtomicReference
import org.json.JSONObject
import org.json.JSONTokener

/**
 * WebView di sessione per i tool ``browser_*``: una pagina che **resta aperta**.
 *
 * Perché non riusa quella di [AgenticSearchBridge]: `fetchUrl` fa `loadUrl` sulla
 * stessa istanza, quindi una `web_fetch` durante una sessione porterebbe via la
 * pagina sotto i piedi. Ogni WebView in più costa (~+100 MB misurati sul Titan 2
 * il 29/08, interamente restituiti alla chiusura), ed esiste solo finché la sua
 * sessione è aperta.
 *
 * Un'istanza per sessione, e una sessione per agente (`browser.py`): Jenny e
 * ogni aiutante hanno la loro pagina. [slot] sceglie il profilo — `0` è quello
 * storico, `jenny-browser-session`, gli altri `jenny-browser-session-<slot>` —
 * così la chiusura di una sessione svuota i cookie suoi e non quelli di
 * un'altra aperta. Il costruttore a un argomento resta, e vale lo slot 0: un
 * chiamante che non conosce gli slot continua a funzionare.
 *
 * **Invariante che regge tutto: ogni tocco della WebView passa dal main thread**
 * ([handler], o [MainHop] per i salti che aspettano l'esito).
 * Creazione, `loadUrl`, letture di `url`/`title`, `evaluateJavascript`,
 * `destroy`, e le API del profilo (`ProfileStore` e `Profile` sono
 * `@UiThread`). Non è pignoleria: la WebView pretende il main thread e lo verifica
 * lei stessa (`checkThread`), quindi un accessore che legge lo stato dal thread
 * chiamante non dà un dato sbagliato, fa crashare l'app.
 *
 * Il [WebViewClient] è installato **una volta sola** alla creazione, non
 * riassegnato a ogni chiamata come in `AgenticSearchBridge.evaluateOnPage`: qui
 * deve sopravvivere alle navigazioni, perché è lui che le vede.
 */
class JennyBrowserBridge(context: Context, slot: Int, private val persistent: Boolean) {

    constructor(context: Context, slot: Int) : this(context, slot, false)

    constructor(context: Context) : this(context, 0, false)

    companion object {
        private const val TAG = "JennyBrowser"

        /** Detto quando non c'e' nessuna pagina su cui lavorare. */
        private const val NO_PAGE =
            "no page is open in Kira's browser: open the address first, then try again"
        private const val DEFAULT_TIMEOUT_SECONDS = 30L
        // Motore di pagina: `v2` e' quello nuovo (shadow DOM, attese, verifica
        // del testo, cancello sull'azione); `v1` rifa' il motore di prima.
        private const val ENGINE_V1 = "v1"
        private const val ENGINE_V2 = "v2"
        private const val PROFILE_NAME = "jenny-browser-session"
        private const val PERSISTENT_PROFILE_NAME = "kira-browser-main"
        private const val SETTLE_QUIET_MS = 400L
        private const val NOT_STARTED = "the browser did not open: the page never started loading"

        /**
         * Il cancello di [open] e di [evaluate]: chi tocca la pagina (il main
         * thread) e chi ci rinuncia (il chiamante, a tetto scaduto).
         * [GATE_FAILED] e' solo di [open]: il main l'aveva preso, ma `loadUrl`
         * ha sollevato e nessuna pagina e' partita.
         */
        private const val GATE_OPEN = 0
        private const val GATE_LOADING = 1
        private const val GATE_ABANDONED = 2
        private const val GATE_FAILED = 3

        /**
         * Tetto della cache dei verdetti per host. I nomi li sceglie la pagina
         * (`JennyBrowserGuard.blocked` è visibile a ogni frame): senza tetto,
         * una pagina che chiede nomi casuali in un ciclo la fa crescere finché
         * il processo vive. Oltre il tetto esce il meno usato di
         * recente: un verdetto perso si ricalcola, non si sbaglia.
         */
        private const val MAX_HOST_VERDICTS = 256

        /**
         * Quanto il thread JavaBridge aspetta un DNS per la guardia lato
         * pagina. Il costruttore di `WebSocket` è sincrono, quindi la pagina
         * resta ferma finché il nativo non risponde; oltre il tetto si
         * risponde «bloccato» (nel dubbio si blocca) e la risoluzione finisce
         * da sola in cache per la volta dopo.
         */
        private const val GUARD_DNS_TIMEOUT_MS = 2_000L

        /** Un avviso nel log al massimo ogni tanto, per le voci che una pagina
         *  può far ripetere a piacere (v. [warnThrottled]). */
        private const val WARN_INTERVAL_MS = 10_000L

        /**
         * Suffissi pubblici a due livelli, per non ridurre `amazon.co.uk` a
         * `co.uk` — che aprirebbe il perimetro a **tutto** il Regno Unito.
         * E' una lista corta e dichiaratamente parziale: la Public Suffix List
         * completa e' migliaia di voci e non vale il peso qui. Un suffisso che
         * manca rende il perimetro piu' largo, mai piu' stretto, quindi il modo
         * di sbagliare e' permettere troppo e non bloccare a torto.
         */
        private val TWO_LEVEL_SUFFIXES = setOf(
            "co.uk", "org.uk", "ac.uk", "gov.uk", "me.uk", "net.uk",
            "com.au", "net.au", "org.au", "co.jp", "ne.jp", "or.jp",
            "com.br", "com.mx", "com.ar", "com.tr", "com.cn", "com.tw",
            "co.in", "co.nz", "co.za", "co.kr", "com.sg", "com.hk",
        )

        /**
         * Le stesse reti di ``jenny/security/network.py::_BLOCKED_NETWORKS``.
         *
         * Vivono qui e non solo in Python perché con una sessione interattiva
         * **Python l'indirizzo di un link non lo vede mai**: il modello clicca,
         * Chromium naviga. Questo è l'unico strato che vede dove porta un click,
         * un redirect o una sottorisorsa.
         */
        private val BLOCKED_V4 = listOf(
            "0.0.0.0" to 8, "10.0.0.0" to 8, "100.64.0.0" to 10, "127.0.0.0" to 8,
            "169.254.0.0" to 16, "172.16.0.0" to 12, "192.168.0.0" to 16,
            // Il broadcast: non e' mai un server (`_NEVER_A_SERVER` in Python).
            // Il multicast (224.0.0.0/4, ff00::/8) lo dice `isMulticastAddress`.
            "255.255.255.255" to 32,
        )

        /**
         * I profili per cui questo processo ha già tentato di buttare la copia
         * lasciata su disco, uno per slot. Una volta sola per nome perché dopo
         * il primo `getOrCreateProfile` il profilo è «caricato in memoria» e
         * `deleteProfile` solleva sempre, fino alla morte del processo. Solo
         * main thread, quindi senza sincronizzazione.
         */
        private val leftoverProfilesHandled = HashSet<String>()

        // -------------------------------------------------------------- guardia
        //
        // Di processo e non di sessione: la usano tutte le sessioni e la WebView
        // della ricerca ([blockedResponse]), e il verdetto su un nome non
        // dipende da chi lo chiede.

        // LRU con tetto (v. MAX_HOST_VERDICTS); letta e scritta da più thread
        // (IO di Chromium, JavaBridge, Python), sempre sotto il suo monitor.
        private val hostVerdicts = object : LinkedHashMap<String, Boolean>(64, 0.75f, true) {
            override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, Boolean>?) =
                size > MAX_HOST_VERDICTS
        }

        private val lastWarnAt = AtomicLong(0L)
        private val suppressedWarnings = AtomicInteger(0)

        /**
         * L'IPv4 che un indirizzo IPv6 porta dentro, nelle forme che arrivano a un
         * IPv4 vero: IPv4-mapped (`::ffff:a.b.c.d`), NAT64 (`64:ff9b::a.b.c.d`,
         * che un DNS64 restituisce per un nome solo IPv4) e 6to4 (`2002:AABB:CCDD::`,
         * l'IPv4 nei due gruppi dopo il prefisso). Per ognuna il verdetto e' quello
         * dell'IPv4 incapsulato: `64:ff9b::7f00:1` e' il loopback, e `2002:c0a8:101::`
         * la LAN. `null` se l'indirizzo non ne porta.
         */
        private fun embeddedIpv4(b: ByteArray): ByteArray? {
            fun zero(range: IntRange) = range.all { b[it] == 0.toByte() }
            return when {
                zero(0..9) && b[10] == 0xFF.toByte() && b[11] == 0xFF.toByte() -> b.copyOfRange(12, 16)
                b[0] == 0x00.toByte() && b[1] == 0x64.toByte() && b[2] == 0xFF.toByte() &&
                    b[3] == 0x9B.toByte() && zero(4..11) -> b.copyOfRange(12, 16)
                b[0] == 0x20.toByte() && b[1] == 0x02.toByte() -> b.copyOfRange(2, 6)
                else -> null
            }
        }

        private fun isBlockedAddress(addr: InetAddress): Boolean {
            if (addr.isLoopbackAddress || addr.isLinkLocalAddress ||
                addr.isSiteLocalAddress || addr.isAnyLocalAddress || addr.isMulticastAddress) return true
            when (addr) {
                is Inet4Address -> {
                    val b = addr.address
                    val v = ((b[0].toInt() and 0xFF) shl 24) or ((b[1].toInt() and 0xFF) shl 16) or
                        ((b[2].toInt() and 0xFF) shl 8) or (b[3].toInt() and 0xFF)
                    for ((net, bits) in BLOCKED_V4) {
                        val n = InetAddress.getByName(net).address
                        val nv = ((n[0].toInt() and 0xFF) shl 24) or ((n[1].toInt() and 0xFF) shl 16) or
                            ((n[2].toInt() and 0xFF) shl 8) or (n[3].toInt() and 0xFF)
                        val mask = if (bits == 0) 0 else (-1 shl (32 - bits))
                        if ((v and mask) == (nv and mask)) return true
                    }
                }
                is Inet6Address -> {
                    val b = addr.address
                    // fc00::/7 (unique local) — fe80::/10 lo copre già isLinkLocalAddress
                    if ((b[0].toInt() and 0xFE) == 0xFC) return true
                    // ::/96: `::` e le IPv4-compatibili, deprecate. `::127.0.0.1` e'
                    // il loopback in una forma che `isLoopbackAddress` non riconosce
                    // (vale solo per `::1`); come in Python, l'intera /96 non e' mai
                    // un server.
                    if ((0..11).all { b[it] == 0.toByte() }) return true
                    // ::ffff:0:0:0/96, la forma «tradotta» di SIIT (::ffff:0:a.b.c.d):
                    // non e' una IPv4-mapped, e fuori da un traduttore non porta a
                    // nessun server. Come in Python, bloccata intera.
                    if ((0..7).all { b[it] == 0.toByte() } && b[8] == 0xFF.toByte() &&
                        b[9] == 0xFF.toByte() && b[10] == 0.toByte() && b[11] == 0.toByte()) return true
                    // 64:ff9b:1::/48, il NAT64 di uso locale: il prefisso li' non ha
                    // lunghezza fissa, quindi l'IPv4 dentro non si sa estrarre.
                    if (b[0] == 0x00.toByte() && b[1] == 0x64.toByte() && b[2] == 0xFF.toByte() &&
                        b[3] == 0x9B.toByte() && b[4] == 0x00.toByte() && b[5] == 0x01.toByte()) return true
                    embeddedIpv4(b)?.let { return isBlockedAddress(InetAddress.getByAddress(it)) }
                }
            }
            return false
        }

        /** Verdetto per hostname, con cache. Risolve: **mai dal main thread**. */
        private fun isBlockedHost(host: String): Boolean {
            cachedVerdict(host)?.let { return it }
            val verdict = try {
                InetAddress.getAllByName(host).any { isBlockedAddress(it) }
            } catch (e: Exception) {
                // Il nome lo sceglie la pagina: un avviso per ogni nome nuovo
                // sarebbe un log che la pagina scrive a piacere.
                warnThrottled("DNS failed (${e.javaClass.simpleName}): host blocked")
                // In dubbio si blocca, ma non si ricorda: la cache è di processo,
                // e un calo di rete terrebbe fuori la ricerca fino al riavvio.
                return true
            }
            synchronized(hostVerdicts) { hostVerdicts[host] = verdict }
            return verdict
        }

        private fun cachedVerdict(host: String): Boolean? = synchronized(hostVerdicts) { hostVerdicts[host] }

        /**
         * Un `Log.w` al massimo ogni [WARN_INTERVAL_MS], con il numero di quelli
         * taciuti nel frattempo. Per le voci che una pagina visitata può far
         * ripetere quanto vuole: nomi irrisolvibili, connessioni dirette rifiutate.
         */
        private fun warnThrottled(message: String) {
            val now = System.currentTimeMillis()
            val last = lastWarnAt.get()
            if (now - last < WARN_INTERVAL_MS || !lastWarnAt.compareAndSet(last, now)) {
                suppressedWarnings.incrementAndGet()
                return
            }
            val skipped = suppressedWarnings.getAndSet(0)
            Log.w(TAG, if (skipped > 0) "$message (+$skipped similar suppressed)" else message)
        }

        /** Controllo sincrono, senza DNS: è tutto ciò che si può fare sul main thread. */
        private fun isBlockedLiteral(uri: Uri): Boolean {
            val host = uri.host ?: return true
            val scheme = (uri.scheme ?: "").lowercase()
            if (scheme != "http" && scheme != "https") return true
            if (!host.any { it.isDigit() || it == ':' }) return false   // non è un IP letterale
            return try { isBlockedAddress(InetAddress.getByName(host)) } catch (e: Exception) { false }
        }

        /**
         * Il verdetto sulle richieste HTTP, senza stato di sessione: lo usano la
         * sessione di browser ([blockedResponseFor]) e la WebView della ricerca e
         * del fetch (`AgenticSearchBridge`), che fino al 02/11/2026 non aveva
         * nessuna guardia e lasciava a una pagina scaricata da `web_fetch` le
         * sottorisorse verso la LAN. `null` vuol dire «lascia passare».
         * [onHostBlocked] gira quando a fermare la richiesta è l'host (non lo
         * schema): è lì che la sessione si annota l'indirizzo per dirlo al modello.
         * Gira su un thread di lavoro: qui il DNS si può risolvere.
         */
        internal fun blockedResponse(uri: Uri, onHostBlocked: () -> Unit): WebResourceResponse? {
            val scheme = (uri.scheme ?: "").lowercase()
            if (scheme != "http" && scheme != "https") {
                return WebResourceResponse("text/plain", "utf-8", ByteArrayInputStream(ByteArray(0)))
            }
            val host = uri.host ?: return null
            if (isBlockedHost(host)) {
                // Una pagina può chiedere mille sotto-risorse private in un ciclo.
                warnThrottled("request to a private or unresolvable host blocked")
                onHostBlocked()
                return WebResourceResponse("text/plain", "utf-8", ByteArrayInputStream(ByteArray(0)))
            }
            return null
        }

        // I DNS chiesti dalla guardia lato pagina, fuori dal thread JavaBridge (v.
        // GUARD_DNS_TIMEOUT_MS). Due thread e una coda corta: una pagina che
        // chiede mille nomi non crea mille thread, e una coda piena vuol dire
        // «bloccato». Di processo, come la cache: lo usano tutte le WebView.
        private val guardDns = ThreadPoolExecutor(
            2, 2, 30L, TimeUnit.SECONDS, ArrayBlockingQueue(32),
        ) { r -> Thread(r, "jenny-browser-guard-dns").apply { isDaemon = true } }
            .apply { allowCoreThreadTimeOut(true) }

        // La guardia di rete lato pagina, letta una volta: v.
        // installNetworkGuardOnMain. R.raw e non getIdentifier, per lo stesso
        // motivo di `agentJs`. Solo main thread, quindi senza sincronizzazione.
        private var networkGuardSource: String? = null

        private fun networkGuardJs(context: Context): String =
            networkGuardSource ?: context.applicationContext.resources
                .openRawResource(R.raw.browser_network_guard)
                .bufferedReader().use { it.readText() }
                .also { networkGuardSource = it }

        /**
         * La domanda che la guardia lato pagina fa prima di aprire un WebSocket (o
         * un WebTransport): questo host sta dentro la rete del telefono? È lo
         * **stesso** verdetto, con la stessa cache, di `shouldInterceptRequest`.
         *
         * Visibile a ogni pagina che le due WebView aprono, ed è voluto: dice soltanto
         * «bloccato o irrisolvibile» di un nome che la pagina ha già in mano, cioè
         * quel che una `fetch` verso quel nome le direbbe comunque.
         *
         * Gira sul thread JavaBridge, e il JS della pagina aspetta la risposta
         * (il costruttore di `WebSocket` è sincrono): un DNS lento lì congelava la
         * pagina per tutta la sua durata. Il verdetto in cache risponde subito;
         * altrimenti il DNS va su [guardDns] e si aspetta al massimo
         * [GUARD_DNS_TIMEOUT_MS] — poi «bloccato», e la risoluzione arriva in
         * cache da sola. Coda piena: «bloccato» anche lì.
         */
        private class NetworkGuard {
            @JavascriptInterface
            fun blocked(host: String): Boolean {
                val h = host.trim().removePrefix("[").removeSuffix("]")
                if (h.isEmpty()) return true
                val verdict = cachedVerdict(h) ?: try {
                    guardDns.submit(Callable { isBlockedHost(h) })
                        .get(GUARD_DNS_TIMEOUT_MS, TimeUnit.MILLISECONDS)
                } catch (e: Exception) {
                    // Timeout, coda piena o interruzione: nel dubbio si blocca.
                    true
                }
                if (verdict) warnThrottled("direct connection refused (WebSocket/WebTransport)")
                return verdict
            }
        }

        /**
         * Le connessioni che `shouldInterceptRequest` non vede: WebSocket,
         * WebTransport, WebRTC. Chromium le apre fuori dal percorso delle richieste
         * HTTP, quindi il filtro sugli indirizzi privati non le fermava — una
         * pagina visitata dall'agente poteva parlare coi servizi della LAN su
         * `ws://192.168.x.y`.
         *
         * Rimedio parziale e dichiarato come tale: uno script iniettato a inizio
         * documento (`res/raw/browser_network_guard.js`) avvolge i costruttori nei
         * frame della pagina. Non copre i Worker né un frame in cui lo script non
         * arriva — v. il commento in testa allo script, che elenca i limiti.
         * Senza `DOCUMENT_START_SCRIPT` la guardia non c'è, e lo si scrive nel log
         * invece di fingere.
         *
         * Di processo come il verdetto: la installano la sessione di browser e la
         * WebView della ricerca e del fetch (`AgenticSearchBridge`), che fino al
         * 02/11/2026 caricava pagine col JavaScript acceso e nessuna guardia per
         * le connessioni dirette.
         */
        internal fun installNetworkGuardOnMain(wv: WebView, context: Context) {
            if (!WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)) {
                Log.w(TAG, "No DOCUMENT_START_SCRIPT: WebSocket/WebRTC to the LAN stay unguarded")
                return
            }
            try {
                wv.addJavascriptInterface(NetworkGuard(), "JennyBrowserGuard")
                WebViewCompat.addDocumentStartJavaScript(wv, networkGuardJs(context), setOf("*"))
            } catch (e: Exception) {
                Log.e(TAG, "Browser network guard not installed", e)
            }
        }
    }

    private fun downloadHookJs(): String = """
        (function(){
          if (window.__kiraDownloadHook) return; window.__kiraDownloadHook = true;
          document.addEventListener('click', function(ev){
            try {
              var t = ev.target;
              var a = t && t.closest ? t.closest('a[download], a[href^="blob:"], a[href^="data:"]') : null;
              if (!a) return;
              var href = a.href || a.getAttribute('href') || '';
              if (href.indexOf('blob:') !== 0 && href.indexOf('data:') !== 0) return;
              var name = a.getAttribute('download') || '';
              ev.preventDefault(); ev.stopPropagation();
              (async function(){
                try {
                  var r = await fetch(href); var b = await r.blob();
                  var buf = new Uint8Array(await b.arrayBuffer());
                  var s = '';
                  for (var i = 0; i < buf.length; i += 0x8000) {
                    s += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
                  }
                  KiraDownload.save(btoa(s), b.type || '', name);
                } catch (e) { try { KiraDownload.failed(String(e)); } catch (x) {} }
              })();
            } catch (e) {}
          }, true);
        })();
    """.trimIndent()

    private val handler = Handler(Looper.getMainLooper())
    // Il browser principale di Kira (quello dell'utente, non degli aiutanti) ha
    // un profilo **che resta**: ci si accede una volta e i cookie sopravvivono
    // alla chiusura della sessione e al riavvio. Gli aiutanti restano in
    // incognito, svuotati alla chiusura.
    private val profileName = when {
        persistent -> PERSISTENT_PROFILE_NAME
        slot == 0 -> PROFILE_NAME
        else -> "$PROFILE_NAME-$slot"
    }
    private val appContext = context.applicationContext
    private var webView: WebView? = null

    // Il profilo separato agganciato alla WebView di questa sessione, o `null`
    // se non c'e' (WebView senza MULTI_PROFILE, aggancio fallito, sessione
    // chiusa). Scritto solo dal main thread; @Volatile perche' `isIsolated`
    // lo legge dal thread di Python.
    @Volatile private var profile: Profile? = null

    // L'ultimo indirizzo davvero caricato, e se la sessione e' stata chiusa da
    // un `browser_close`. Servono a riaprire la pagina da soli quando la vista
    // sparisce sotto (renderer morto, WebView distrutta dal sistema) invece di
    // rispondere una stringa vuota che il modello non sa leggere.
    private val lastUrl = AtomicReference<String?>(null)
    private val closedOnPurpose = AtomicBoolean(false)
    private val noPageReason = AtomicReference<String?>(null)

    private val generation = AtomicInteger(0)
    private val loading = AtomicBoolean(false)
    private val lastError = AtomicReference<String?>(null)
    private val lastFinishAt = AtomicReference(0L)

    // L'ultimo indirizzo rifiutato dalla guardia. Serve a **dirlo**: un blocco
    // muto lascia il modello davanti a un about:blank vuoto, che sembra un sito
    // rotto e invita a riprovare. Misurato sul telefono il 29/08 con un redirect
    // di httpbin verso 192.168.1.1: fermato correttamente, e raccontato come
    // "0 elementi".
    private val lastBlocked = AtomicReference<String?>(null)

    // Il dominio su cui la sessione e' stata aperta. Una navigazione che ne esce
    // viene fermata: e' la difesa piu' forte contro una pagina che prova a
    // portare la sessione altrove, ed e' anche l'unica che vede un click,
    // perche' l'indirizzo di destinazione Python non lo conosce mai.
    // Uscire resta possibile, ma come atto esplicito: un browser_open sul nuovo
    // indirizzo, che ripassa dalla validazione e sposta il perimetro.
    private val scopeDomain = AtomicReference<String?>(null)

    // Vero mentre un browser_open sta caricando. Il perimetro non vale sulla
    // catena di redirect di un'apertura esplicita: chiedere una pagina
    // significa accettare dove quella pagina dice di andare per mostrarsi.
    // Misurato il 29/08: senza questo, la pagina di accesso di Wikipedia non si
    // apre — rimbalza su auth.wikimedia.org, e il recinto appena piantato la
    // ferma. Il guardiano sugli indirizzi privati invece resta attivo sempre:
    // quello non e' una preferenza sull'ambito, e' il confine della rete di casa.
    private val openInFlight = AtomicBoolean(false)

    /** La connessione CDP, aperta alla prima richiesta (v. ``cdpReady``). */
    @Volatile
    private var cdp: BrowserCdp? = null

    // R.raw.browser_agent e non getIdentifier("browser_agent"): la build di
    // release offusca i nomi delle risorse (nell'APK il file diventa `res/XX.js`),
    // quindi cercarlo per nome a runtime funziona in debug e fallisce dove conta.
    // La costante e risolta a compile time e sopravvive all'offuscamento.
    private val agentJs: String by lazy {
        appContext.resources.openRawResource(R.raw.browser_agent)
            .bufferedReader().use { it.readText() }
    }

    // Le tre librerie compilate dentro `browser_lib.js`: nome accessibile e ruolo
    // (dom-accessibility-api), un selettore stabile per ritrovare un elemento
    // (@medv/finder), scrittura nei campi che i framework vedono (text-field-edit).
    // R.raw come sopra: in release i nomi delle risorse sono offuscati.
    private val libJs: String by lazy {
        appContext.resources.openRawResource(R.raw.browser_lib)
            .bufferedReader().use { it.readText() }
    }

    // Si installa **nella stessa** `evaluateJavascript` che esegue il motore: una
    // chiamata in piu' per ogni passo costava un giro sul main thread, e una
    // navigazione butta via `window.__kiraLib` comunque. Se la libreria manca o
    // solleva, il motore ricade sui suoi percorsi di prima (`catch` e via).
    private val libInstallJs: String by lazy {
        "(function(){try{if(!window.__kiraLib){" + libJs + "}}catch(e){}})();\n"
    }

    /** Dominio registrabile, per confronto di perimetro. Euristica, v. sopra. */
    private fun registrable(host: String): String {
        val labels = host.lowercase().trimEnd('.').split('.')
        if (labels.size <= 2) return labels.joinToString(".")
        val lastTwo = labels.takeLast(2).joinToString(".")
        val take = if (lastTwo in TWO_LEVEL_SUFFIXES) 3 else 2
        return labels.takeLast(take).joinToString(".")
    }

    // ------------------------------------------------------------------ ciclo di vita

    private fun ensureWebViewOnMain() {
        if (webView != null) return
        // Prima della creazione: dopo non vale per questa WebView.
        KiraDevtools.enableOnce(appContext)
        val wv = HiddenWebView.create(appContext, TAG, images = true).apply {
            webViewClient = sessionClient()
        }
        // Incognito: cookie e storage separati dal barattolo globale che usa
        // web_fetch, e svuotati alla chiusura ([wipeProfileOnMain]). Verificato
        // supportato sul Titan 2 (WebView 143) il 29/08; dove non c'è, la
        // sessione resta sul profilo di default e lo diciamo a Python invece di
        // fingere isolamento.
        if (WebViewFeature.isFeatureSupported(WebViewFeature.MULTI_PROFILE)) {
            try {
                val store = ProfileStore.getInstance()
                if (!persistent) discardLeftoverProfileOnMain(store)
                val p = store.getOrCreateProfile(profileName)
                WebViewCompat.setProfile(wv, p.name)
                profile = p
                guardServiceWorkersOnMain(p)
            } catch (e: Exception) {
                Log.e(TAG, "Browser profile not attached", e)
            }
        }
        // **I download della pagina.** Un click su «scarica» in una pagina non
        // passa da nessun nostro strumento: la WebView lo consegna qui e basta.
        // Senza listener il file finiva nel nulla — «ha generato l'immagine, ha
        // premuto scarica, sul telefono non e' arrivato niente» (08/12/2026).
        // Si scarica su un thread e si consegna a `KiraFilesBridge`, la stessa
        // porta che mette i file in Pictures/Kira.
        wv.setDownloadListener { url, _, contentDisposition, mime, _ ->
            capturePageDownload(url, contentDisposition, mime)
        }
        installNetworkGuardOnMain(wv, appContext)
        // Il download che parte dalla pagina: un `blob:` o un `data:` non passa
        // dal DownloadListener, quindi si guarda il click e si prendono i byte.
        try {
            pageUserAgent = wv.settings.userAgentString ?: ""
            wv.addJavascriptInterface(PageDownloads(), "KiraDownload")
            if (WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)) {
                WebViewCompat.addDocumentStartJavaScript(wv, downloadHookJs(), setOf("*"))
            }
        } catch (e: Exception) {
            Log.e(TAG, "download hook not installed", e)
        }
        webView = wv
    }

    /**
     * Le richieste fatte da un service worker non passano dal [WebViewClient]
     * della WebView ma dal `ServiceWorkerClient` del profilo: senza questo, una
     * pagina che registra un worker aveva un secondo modo di arrivare in LAN,
     * via HTTP stavolta. Sul profilo **separato** della sessione, e solo lì: il
     * controller del profilo di default è quello della SPA e di `web_fetch`.
     * Senza profilo separato (MULTI_PROFILE assente o aggancio fallito) il buco
     * resta: è un limite noto e accettato, non un difetto da scoprire.
     */
    private fun guardServiceWorkersOnMain(p: Profile) {
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.SERVICE_WORKER_SHOULD_INTERCEPT_REQUEST)) {
            Log.w(TAG, "No SERVICE_WORKER_SHOULD_INTERCEPT_REQUEST: service worker requests unguarded")
            return
        }
        try {
            p.serviceWorkerController.setServiceWorkerClient(object : ServiceWorkerClient() {
                override fun shouldInterceptRequest(request: WebResourceRequest): WebResourceResponse? =
                    blockedResponseFor(request.url, isMainFrame = false)
            })
        } catch (e: Exception) {
            Log.e(TAG, "Browser service worker guard not installed", e)
        }
    }

    /**
     * Il verdetto della sessione: quello di processo ([blockedResponse]), più
     * l'indirizzo rifiutato annotato per dirlo al modello. Lo chiedono la
     * pagina ([sessionClient]) e i suoi service worker ([guardServiceWorkersOnMain]).
     */
    private fun blockedResponseFor(uri: Uri, isMainFrame: Boolean): WebResourceResponse? =
        blockedResponse(uri) { if (isMainFrame) lastBlocked.set(uri.toString()) }

    /**
     * Butta il profilo rimasto su disco da un processo precedente, **prima**
     * che questo processo lo carichi.
     *
     * È l'unico momento in cui `deleteProfile` può riuscire: la documentazione
     * di `ProfileStore` lo fa sollevare sia con WebView vive sul profilo, sia
     * con un profilo già caricato in memoria da `getOrCreateProfile` — cioè
     * sempre, dopo la prima sessione. Senza questo passaggio un processo
     * ucciso prima di `browser_close` (o un APK vecchio, dove la cancellazione
     * non riusciva mai) lascerebbe cookie e login alla sessione successiva.
     */
    private fun discardLeftoverProfileOnMain(store: ProfileStore) {
        if (!leftoverProfilesHandled.add(profileName)) return
        try {
            if (store.deleteProfile(profileName)) {
                Log.i(TAG, "Discarded browser profile left by a previous process")
            }
        } catch (e: Exception) {
            Log.w(TAG, "Could not discard leftover browser profile", e)
        }
    }

    /**
     * Svuota il profilo della sessione: cookie e storage web (la cache HTTP
     * la svuota [close] dalla WebView, prima di distruggerla). Main thread,
     * **dopo** `destroy()` della WebView.
     *
     * Non basta `deleteProfile`: è `@UiThread` (chiamato dal thread di Python
     * solleva) e, anche sul main, rifiuta un profilo già caricato in memoria —
     * che dopo `getOrCreateProfile` lo è fino alla morte del processo. Il
     * `catch` muto che c'era prima inghiottiva proprio questo, e cookie e
     * login sopravvivevano a `browser_close`. Qui si svuota quello che il
     * profilo espone, e la cancellazione si tenta lo stesso: se una WebView
     * futura la permette, tanto meglio; se no lo si scrive nel log.
     */
    private fun wipeProfileOnMain(p: Profile) {
        try {
            p.cookieManager.removeAllCookies(null)
            p.cookieManager.flush()
            p.webStorage.deleteAllData()
        } catch (e: Exception) {
            Log.e(TAG, "Browser profile wipe failed", e)
        }
        try {
            ProfileStore.getInstance().deleteProfile(profileName)
        } catch (e: IllegalStateException) {
            // Il caso atteso nello stesso processo: il profilo resta caricato
            // (vuoto) e si butta dal disco all'avvio del prossimo processo.
            Log.i(TAG, "Browser profile stays loaded until process exit (wiped): ${e.message}")
        } catch (e: Exception) {
            Log.e(TAG, "Browser profile delete failed", e)
        }
    }

    private fun sessionClient(): WebViewClient = object : WebViewClient() {
        // Il renderer è condiviso da tutte le WebView dell'app: se muore e una
        // sola risponde false, cade il processo intero, gateway compreso. La
        // sessione del browser finisce qui; la prossima apertura ne fa una nuova.
        override fun onRenderProcessGone(view: WebView?, detail: RenderProcessGoneDetail?): Boolean {
            Log.w(TAG, "WebView renderer gone: the browser session ends")
            KiraLog.write(appContext, "browser: the page's renderer stopped (last url=${lastUrl.get()})")
            if (webView === view) webView = null
            view?.destroy()
            return true
        }

        override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
            val uri = request?.url ?: return false
            if (isBlockedLiteral(uri)) {
                Log.w(TAG, "navigazione bloccata (letterale): $uri")
                if (request.isForMainFrame) lastBlocked.set(uri.toString())
                return true
            }
            // Con la schermata aperta l'utente naviga dove vuole: il recinto
            // torna a valere quando la chiude, sulla pagina dove e' arrivato.
            if (request.isForMainFrame && !openInFlight.get() && !KiraWatch.screenOpen()) {
                val scope = scopeDomain.get()
                val host = uri.host
                if (scope != null && host != null && registrable(host) != scope) {
                    Log.w(TAG, "fuori perimetro ($scope): $uri")
                    lastBlocked.set("PERIMETRO|$scope|$uri")
                    return true
                }
            }
            return false
        }

        // Gira su un thread di lavoro: qui il DNS si può risolvere. Vede ogni
        // richiesta **HTTP** della pagina, main frame compreso — non le
        // connessioni WebSocket/WebTransport/WebRTC, che Chromium apre fuori da
        // questo percorso (le copre, in parte, installNetworkGuardOnMain), né
        // quelle dei service worker (guardServiceWorkersOnMain).
        override fun shouldInterceptRequest(
            view: WebView?, request: WebResourceRequest?
        ): WebResourceResponse? {
            val uri = request?.url ?: return null
            return blockedResponseFor(uri, request.isForMainFrame)
        }

        override fun onPageStarted(view: WebView?, url: String?, favicon: android.graphics.Bitmap?) {
            if (url != null && url.startsWith("http")) lastUrl.set(url)
            generation.incrementAndGet()
            loading.set(true)
            lastError.set(null)
        }

        override fun onPageFinished(view: WebView?, url: String?) {
            loading.set(false)
            lastFinishAt.set(System.currentTimeMillis())
        }

        override fun onReceivedError(
            view: WebView?, request: WebResourceRequest?, error: WebResourceError?
        ) {
            if (request?.isForMainFrame == true) {
                lastError.set("WebView error: ${error?.description ?: "unknown"}")
                loading.set(false)
                lastFinishAt.set(System.currentTimeMillis())
            }
        }
    }

    /**
     * Distrugge la sessione e ne svuota il profilo (cookie, storage, cache).
     *
     * Tutto il lavoro sulla WebView e sul profilo sta nel salto sul main: le
     * API di `ProfileStore` e `Profile` sono `@UiThread`. È l'unico salto
     * che chiede `runLate`: a tetto scaduto il blocco resta in coda e gira
     * appena il main si libera — la pulizia arriva in ritardo, non si perde.
     * Lo stato di questo lato (verdetti, recinto, avvisi) si butta subito
     * comunque.
     */
    fun close(): String {
        MainHop.call(10_000L, Unit, TAG, runLate = true) {
            // La vista a schermo intero tiene la WebView: prima si chiude lei,
            // altrimenti `destroy` la lascerebbe appesa a una finestra morta.
            KiraWatch.activity?.finish()
            val wv = webView
            webView = null
            closedOnPurpose.set(true)
            val p = profile
            profile = null
            // La cache si svuota dalla WebView, quindi prima di distruggerla;
            // cookie e storage dal profilo, dopo: `deleteProfile` rifiuta un
            // profilo con WebView vive. Il `finally` tiene la distruzione
            // anche se uno dei due passi prima solleva: la WebView non e' piu'
            // in `webView`, e senza `destroy` resterebbe viva e irraggiungibile.
            try {
                wv?.stopLoading()
                if (p != null) wv?.clearCache(true)
            } finally {
                wv?.destroy()
            }
            if (p != null) {
                if (persistent) {
                    // I cookie restano su disco: si scrivono, non si cancellano.
                    try { p.cookieManager.flush() } catch (e: Exception) { Log.w(TAG, "cookie flush failed", e) }
                } else {
                    wipeProfileOnMain(p)
                }
            }
        }
        synchronized(hostVerdicts) { hostVerdicts.clear() }
        scopeDomain.set(null)
        lastBlocked.set(null)
        return """{"ok":true}"""
    }

    /** Traduce un blocco della guardia in una frase per il modello. */
    private fun describeBlock(raw: String): String {
        if (raw.startsWith("PERIMETRO|")) {
            val parts = raw.split("|", limit = 3)
            return "navigation stopped: the session is open on ${parts[1]} and this " +
                "leads outside it (${parts.getOrElse(2) { "?" }}). If you really mean to go " +
                "there, call browser_open on that address: it is an explicit act and moves " +
                "the perimeter."
        }
        return "navigation refused: $raw is a private or local network address. " +
            "If a redirect brought you here, the starting site is pointing into the " +
            "phone's own network."
    }

    /** Restituisce e consuma l'ultimo blocco, per chi non passa da open(). */
    fun takeNotice(): String {
        val raw = lastBlocked.getAndSet(null) ?: return """{"notice":""}"""
        return """{"notice":${quote(describeBlock(raw))}}"""
    }

    /**
     * La WebView di questa sessione è agganciata al profilo separato? Lo chiede
     * ``browser_open`` (``browser.py``), dopo l'apertura, per avvisare il
     * modello quando i cookie sono quelli di ``web_fetch``.
     *
     * Legge l'aggancio, non il supporto: prima rendeva solo se la WebView
     * supporta `MULTI_PROFILE`, e diceva «isolata» anche quando l'aggancio in
     * [ensureWebViewOnMain] era fallito e la sessione stava sul profilo di
     * default. Prima che la WebView nasca, e dopo [close], è `false`.
     */
    fun isIsolated(): Boolean = profile != null

    // ------------------------------------------------------------------ attese

    /**
     * Aspetta la fine del caricamento **più una finestra di quiete**: senza, su
     * una pagina che si ridisegna da sola si fotografa uno stato a metà.
     */
    private fun awaitSettled(timeoutSeconds: Long): Boolean {
        val deadline = System.currentTimeMillis() + timeoutSeconds * 1000
        while (System.currentTimeMillis() < deadline) {
            if (!loading.get()) {
                val quiet = System.currentTimeMillis() - lastFinishAt.get()
                if (quiet >= SETTLE_QUIET_MS) return true
            }
            Thread.sleep(50)
        }
        return false
    }

    /**
     * Esegue [js] nella pagina e ne aspetta il valore.
     *
     * Lo stesso cancello di [open]. Qui il salto non passa da [MainHop] —
     * l'attesa finisce in una callback — quindi un tetto scaduto non toglie
     * il blocco dalla coda del main, che gira dopo, e il cancello è l'unica
     * cosa che lo ferma. Per uno snapshot
     * sarebbe solo lavoro buttato; per un `act` sarebbe un **click tardivo**,
     * eseguito dopo che il modello ha sentito «timeout» e magari mentre sta
     * già facendo altro. Il main prende il cancello prima di toccare la
     * pagina, questo thread lo chiude prima di rispondere «timeout»: uno dei
     * due soltanto.
     */
    private fun evaluate(js: String, timeoutSeconds: Long): String {
        if (!ensurePageForEvaluate(timeoutSeconds)) {
            return errorJson(noPageReason.get() ?: NO_PAGE)
        }
        val out = AtomicReference("")
        val why = AtomicReference("")
        val done = CountDownLatch(1)
        val gate = AtomicInteger(GATE_OPEN)
        handler.post {
            try {
                val wv = webView
                if (wv == null) {
                    why.set("the page view was gone on the main thread")
                    done.countDown()
                    return@post
                }
                if (!gate.compareAndSet(GATE_OPEN, GATE_LOADING)) {
                    why.set("another page command had the gate")
                    done.countDown()
                    return@post
                }
                wv.evaluateJavascript(js) { v -> out.set(v ?: ""); done.countDown() }
            } catch (e: Exception) {
                // Sul main thread un'eccezione senza `try` abbatte il processo.
                Log.e(TAG, "evaluateJavascript failed on the main thread", e)
                why.set("evaluateJavascript failed: ${e.javaClass.simpleName}")
                done.countDown()
            }
        }
        if (!done.await(timeoutSeconds, TimeUnit.SECONDS)) {
            if (gate.compareAndSet(GATE_OPEN, GATE_ABANDONED)) {
                return errorJson("evaluateJavascript timed out after ${timeoutSeconds}s: the page was not touched")
            }
            // Il cancello l'ha gia' preso il main: lo script e' partito, e un
            // `act` puo' aver cliccato. Dirlo, invece di un «timeout» che
            // suona come «non e' successo niente».
            return errorJson(
                "evaluateJavascript timed out after ${timeoutSeconds}s: " +
                    "the script started without answering, the page may have changed",
            )
        }
        val value = out.get()
        if (value.isEmpty()) {
            // Nessun valore: prima tornava "" e il lato Python lo chiamava
            // «risposta indecifrabile». Il 09/12 era questa la strada, su ogni
            // fotografia. Ora si dice la ragione, e la si scrive nel registro.
            val reason = why.get().ifEmpty { "the page answered with nothing" }
            KiraLog.write(appContext, "browser: no value from the page ($reason)")
            return errorJson(
                "the page did not answer the last command ($reason). Take a fresh snapshot " +
                    "to see where it stands, then continue from there.",
            )
        }
        return value
    }

    /**
     * C'e' una pagina su cui eseguire? Se la vista e' sparita sotto (il renderer
     * e' morto, il sistema l'ha distrutta) la si riapre sull'ultimo indirizzo,
     * da soli: e' la stessa regola del resto, Kira fa il passo o dice perche'.
     */
    private fun ensurePageForEvaluate(timeoutSeconds: Long): Boolean {
        if (webView != null) return true
        if (closedOnPurpose.get()) {
            noPageReason.set("Kira's browser was closed: open the address again")
            return false
        }
        val url = lastUrl.get()
        if (url.isNullOrBlank()) {
            noPageReason.set(NO_PAGE)
            return false
        }
        val failed = MainHop.call(20_000L, "the main thread did not answer", TAG) {
            ensureWebViewOnMain()
            val wv = webView ?: return@call "the phone's WebView did not start, so the page could not be reopened"
            loading.set(true)
            lastError.set(null)
            try {
                wv.loadUrl(url)
                ""
            } catch (e: Exception) {
                "the page could not be reopened: ${e.javaClass.simpleName}"
            }
        }
        if (failed.isNotEmpty()) {
            noPageReason.set(failed)
            KiraLog.write(appContext, "browser: reopen failed ($failed) for $url")
            return false
        }
        awaitSettled(minOf(timeoutSeconds, 15L))
        KiraLog.write(
            appContext,
            "browser: the page view was gone (renderer or system), reopened $url",
        )
        return webView != null
    }

    /**
     * Esegue il motore di pagina con gli argomenti [argsJson].
     *
     * [engine] `v1` spegne tutto quel che e' nuovo e lascia il motore come era
     * prima di questo aggiornamento: e' la via di ritorno se sul telefono qualcosa
     * peggiora, senza rimettere un APK. Il default e' `v2`.
     */
    private fun runAgent(
        argsJson: String, timeoutSeconds: Long, engine: String = ENGINE_V2,
    ): String {
        val prefix = if (engine == ENGINE_V1) "" else libInstallJs
        return evaluate(prefix + agentJs.replace("__ARGS__", argsJson), timeoutSeconds)
    }

    private fun currentUrlAndTitle(): Pair<String, String> =
        MainHop.call(5_000L, Pair("", ""), TAG) {
            Pair(webView?.url ?: "", webView?.title ?: "")
        }

    // ------------------------------------------------------------------ API

    /** Apre [url] e aspetta che la pagina si sia posata. */
    fun open(url: String, timeoutSeconds: Long = DEFAULT_TIMEOUT_SECONDS): String {
        val uri = Uri.parse(url)
        if (isBlockedLiteral(uri)) return errorJson("address not allowed")
        lastBlocked.set(null)
        // Un browser_open e' un atto esplicito: il perimetro si rifa' **dopo**,
        // sull'indirizzo dove la pagina si e' posata davvero. Fino ad allora il
        // recinto vecchio resta al suo posto: durante l'apertura lo sospende
        // `openInFlight`, e un'apertura che fallisce lascia la pagina di prima
        // (o una pagina d'errore), che deve restare recintata. Azzerarlo qui
        // lasciava, a ogni ritorno d'errore, la pagina precedente caricata e
        // senza perimetro.
        openInFlight.set(true)
        // Se la WebView non nasce (il costruttore solleva, per esempio mentre
        // Android aggiorna il provider WebView) o il main thread non risponde
        // entro il tetto, nessuna pagina e' partita: dirlo, invece di
        // aspettare un caricamento che non c'e' e rispondere "ok" con indirizzo
        // e titolo vuoti.
        //
        // Un tetto scaduto oggi toglie il blocco dalla coda (MainHop lo
        // abbandona, e se era gia' partito ne aspetta l'esito). Il cancello
        // resta lo stesso, perche' e' lui a dire **una volta**, per tutti e due
        // i thread, se il caricamento c'e': se un blocco girasse dopo il "non
        // e' partita", la pagina partirebbe senza che nessuno la aspetti o la
        // descriva. Il main lo prende prima di `loadUrl`, questo thread lo
        // chiude prima di dire di no. Chi arriva secondo si adegua.
        val gate = AtomicInteger(GATE_OPEN)
        val started = MainHop.call(10_000L, false, TAG) {
            // Gia' abbandonato: niente WebView da costruire per una pagina che non
            // partira'. Il `compareAndSet` qui sotto resta quello che decide;
            // questa riga risparmia solo il lavoro (visto con la sonda sul
            // telefono il 25/09: restava una WebView viva, `url=null`).
            if (gate.get() == GATE_ABANDONED) return@call false
            ensureWebViewOnMain()
            val wv = webView ?: return@call false
            if (!gate.compareAndSet(GATE_OPEN, GATE_LOADING)) return@call false
            loading.set(true)
            lastError.set(null)
            try {
                wv.loadUrl(url)
                lastUrl.set(url)
                closedOnPurpose.set(false)
            } catch (e: Exception) {
                // Il cancello e' preso ma nessuna pagina parte: lo si scrive
                // nel cancello stesso, e si spegne `loading`, o l'attesa qui
                // sotto durerebbe il tetto intero per un caricamento che non c'e'.
                gate.set(GATE_FAILED)
                loading.set(false)
                throw e   // MainHop lo scrive nel log e vale `false`
            }
            true
        }
        // Un "no" che non riesce a chiudere il cancello vuol dire che il blocco
        // l'ha gia' preso. O la pagina sta partendo (il tetto e' scaduto a
        // meta' strada), e la si aspetta come le altre; o `loadUrl` ha sollevato
        // (GATE_FAILED), e allora l'attesa torna subito perche' `loading` e'
        // spento — il cancello si rilegge dopo, cosi' vale anche per un
        // `loadUrl` che solleva quando questo thread sta gia' aspettando.
        if (!started && gate.compareAndSet(GATE_OPEN, GATE_ABANDONED)) {
            openInFlight.set(false)
            return errorJson(NOT_STARTED)
        }
        val settled = awaitSettled(timeoutSeconds)
        openInFlight.set(false)
        if (gate.get() == GATE_FAILED) {
            return errorJson(NOT_STARTED)
        }
        lastBlocked.getAndSet(null)?.let {
            return errorJson(describeBlock(it))
        }
        lastError.get()?.let { return errorJson(it) }
        val (u, t) = currentUrlAndTitle()
        // Il recinto si pianta dove si e' finiti, non dove si era chiesto, e
        // solo qui: la pagina nuova si e' posata. Senza un host (lettura
        // scaduta) resta quello di prima, che sbaglia per eccesso di chiusura.
        Uri.parse(u).host?.let { scopeDomain.set(registrable(it)) }
        return """{"ok":true,"settled":$settled,"url":${quote(u)},"title":${quote(t)}}"""
    }

    fun snapshot(
        mode: String, filter: String, maxChars: Int,
        timeoutSeconds: Long = DEFAULT_TIMEOUT_SECONDS, engine: String = ENGINE_V2,
    ): String {
        // La versione e' quella del documento: sale quando la pagina cambia, non
        // quando la si guarda. Un ref resta buono finche' il suo elemento e'
        // ancora attaccato al documento in cui e' nato.
        val v = generation.get()
        val args = """{"op":"snapshot","mode":${quote(mode)},"filter":${quote(filter)},""" +
            """"maxChars":$maxChars,"version":$v,"engine":${quote(engine)}}"""
        return runAgent(args, timeoutSeconds, engine)
    }

    /**
     * Esegue i passi di [stepsJson]; se qualcosa ha navigato, aspetta la nuova
     * pagina prima di tornare, così lo snapshot successivo non descrive quella
     * vecchia.
     */
    fun act(
        stepsJson: String, timeoutSeconds: Long = DEFAULT_TIMEOUT_SECONDS,
        engine: String = ENGINE_V2,
    ): String {
        val before = generation.get()
        val raw = runAgent("""{"op":"act","steps":$stepsJson,"engine":${quote(engine)}}""",
            timeoutSeconds, engine)
        val deadline = System.currentTimeMillis() + 1200
        while (System.currentTimeMillis() < deadline && generation.get() == before) {
            Thread.sleep(50)
        }
        if (generation.get() != before) awaitSettled(timeoutSeconds)
        return raw
    }

    /**
     * Un blocco di passi **e** l'attesa della reazione, in un solo attraversamento.
     *
     * Perche': dopo ogni click Python chiamava `settle` ogni 150 ms per un
     * secondo e mezzo — fino a dieci attraversamenti del ponte per sapere una
     * cosa sola, ognuno col trasporto di 42 KB di script. Qui il ciclo sta dove
     * costa: si confrontano le impronte prese **prima** del click (`marks`, che
     * il motore gia' restituisce) con lo stato di adesso, e si torna appena
     * cambiano. Un attraversamento, con i millisecondi veri dentro.
     */
    fun actThenSettle(
        stepsJson: String, timeoutSeconds: Long = DEFAULT_TIMEOUT_SECONDS,
        settleMs: Long = 1500, engine: String = ENGINE_V2,
    ): String {
        val started = System.currentTimeMillis()
        val raw = act(stepsJson, timeoutSeconds, engine)
        val marks = marksOf(raw)
        var reacted = marks == null
        var state = settle(timeoutSeconds, engine)
        val deadline = System.currentTimeMillis() + settleMs
        while (!reacted && System.currentTimeMillis() < deadline) {
            if (differs(marks, state)) {
                reacted = true
                break
            }
            Thread.sleep(120)
            state = settle(timeoutSeconds, engine)
        }
        if (!reacted && differs(marks, state)) reacted = true
        return try {
            // L'esito del blocco viaggia come **stringa**: annidare un oggetto
            // qui dentro vuol dire fidarsi di come la libreria JSON di Android
            // serializza un `Any`, e il lato Python lo rilegge comunque.
            JSONObject()
                .put("actJson", raw)
                .put("reacted", reacted)
                .put("ms", System.currentTimeMillis() - started)
                .toString()
        } catch (e: Exception) {
            raw
        }
    }

    /** Le impronte dell'ultimo passo che le ha prese, o `null`. */
    private fun marksOf(raw: String): JSONObject? = try {
        val parsed = JSONTokener(raw).nextValue() as? JSONObject
        val results = parsed?.optJSONArray("results")
        var found: JSONObject? = null
        if (results != null) {
            for (i in 0 until results.length()) {
                val marks = results.optJSONObject(i)?.optJSONObject("marks")
                if (marks != null) found = marks
            }
        }
        found
    } catch (e: Exception) {
        null
    }

    private fun differs(marks: JSONObject?, stateJson: String): Boolean {
        if (marks == null) return true
        val state = try {
            JSONTokener(stateJson).nextValue() as? JSONObject
        } catch (e: Exception) {
            null
        } ?: return false
        if (state.has("error")) return false
        return marks.opt("muts") != state.opt("muts") ||
            marks.optString("url") != state.optString("url") ||
            marks.optString("focus") != state.optString("focus")
    }

    /**
     * Aspetta che un elemento sia pronto, **dentro Kotlin**.
     *
     * Stessa ragione di [actThenSettle]: il ciclo di `probe` che stava in Python
     * costava fino a sedici attraversamenti per una risposta sola.
     */
    fun probeFor(
        ref: String, role: String, name: String, waitMs: Long = 2500,
        timeoutSeconds: Long = DEFAULT_TIMEOUT_SECONDS, engine: String = ENGINE_V2,
    ): String {
        val started = System.currentTimeMillis()
        var last = probe(ref, role, name, timeoutSeconds, engine)
        val deadline = System.currentTimeMillis() + waitMs
        while (System.currentTimeMillis() < deadline) {
            val parsed = try {
                JSONTokener(last).nextValue() as? JSONObject
            } catch (e: Exception) {
                null
            }
            if (parsed == null || parsed.optBoolean("ready", false)) break
            Thread.sleep(120)
            last = probe(ref, role, name, timeoutSeconds, engine)
        }
        return try {
            val out = JSONObject(last)
            out.put("ms", System.currentTimeMillis() - started)
            out.toString()
        } catch (e: Exception) {
            last
        }
    }

    /**
     * Lo stato della pagina adesso: quante mutazioni ha visto il suo osservatore,
     * da quanto non ne vede, indirizzo e fuoco.
     *
     * Serve a Python per dire se un click ha **fatto qualcosa**, invece di
     * rispondere «ok» a una pagina che non si e' mossa. Il conteggio vive nel
     * documento: dopo una navigazione riparte da zero, e anche quello e' un
     * cambiamento.
     */
    fun settle(timeoutSeconds: Long = DEFAULT_TIMEOUT_SECONDS, engine: String = ENGINE_V2): String =
        runAgent("""{"op":"settle","engine":${quote(engine)}}""", timeoutSeconds, engine)

    /**
     * Un elemento e' pronto a ricevere un'azione? Lo cerca per [ref], o per
     * [role] e [name] quando il ref e' di prima della navigazione.
     *
     * `ready` falso porta la ragione (`why`): spento, coperto, senza misura, non
     * ancora sulla pagina. E' l'attesa delle pagine che si disegnano in due tempi:
     * il bottone c'e' ma non risponde finche' il loro JavaScript non e' arrivato.
     */
    fun probe(
        ref: String, role: String, name: String,
        timeoutSeconds: Long = DEFAULT_TIMEOUT_SECONDS, engine: String = ENGINE_V2,
    ): String {
        val args = """{"op":"probe","ref":${quote(ref)},"role":${quote(role)},""" +
            """"name":${quote(name)},"engine":${quote(engine)}}"""
        return runAgent(args, timeoutSeconds, engine)
    }

    /**
     * Le immagini che la pagina mostra: indirizzo della variante piu' grande
     * del `srcset`, misure vere, alt.
     *
     * Serve a `save_image`. Senza, chi guarda la pagina sa che c'e' una foto ma
     * non che indirizzo ha — e su una pagina con `srcset` l'indirizzo normale e'
     * la miniatura, che e' esattamente quello che l'utente non vuole.
     */
    fun images(timeoutSeconds: Long = DEFAULT_TIMEOUT_SECONDS, engine: String = ENGINE_V2): String =
        runAgent("""{"op":"images","engine":${quote(engine)}}""", timeoutSeconds, engine)

    fun read(ref: String, maxChars: Int, timeoutSeconds: Long = DEFAULT_TIMEOUT_SECONDS): String {
        val args = """{"op":"read","ref":${quote(ref)},"maxChars":$maxChars}"""
        return runAgent(args, timeoutSeconds)
    }

    /**
     * Un download partito dalla pagina: byte su disco, poi nella cartella
     * visibile.
     *
     * `blob:` non arriva qui (non e' un download, e' memoria della pagina):
     * per quelli c'e' [blobBase64].
     */
    private fun capturePageDownload(url: String, disposition: String?, mime: String?) {
        Thread {
            val tmp = File(appContext.cacheDir, "kira-download-${System.nanoTime()}")
            try {
                // Con i cookie e lo user agent della pagina: senza, il server
                // risponde 403 e il file non arriva (era il silenzio di prima).
                val cookies = android.webkit.CookieManager.getInstance().getCookie(url) ?: ""
                val ua = pageUserAgent
                val conn = java.net.URL(url).openConnection() as java.net.HttpURLConnection
                conn.connectTimeout = 15_000
                conn.readTimeout = 30_000
                conn.instanceFollowRedirects = true
                if (cookies.isNotEmpty()) conn.setRequestProperty("Cookie", cookies)
                if (ua.isNotEmpty()) conn.setRequestProperty("User-Agent", ua)
                if (mime != null) conn.setRequestProperty("Accept", "$mime,*/*")
                conn.inputStream.use { input -> tmp.outputStream().use { out -> input.copyTo(out) } }
                val size = tmp.length()
                if (size <= 0L) {
                    reportDownload("Download failed: the server sent an empty file", ok = false)
                    return@Thread
                }
                val name = downloadName(disposition, url, mime)
                val saved = KiraFilesBridge(appContext).export(tmp.absolutePath, name)
                if (saved.startsWith("Error")) {
                    reportDownload(
                        "Download failed: " + saved.removePrefix("Error").trim().take(140), ok = false,
                    )
                } else {
                    reportDownload(
                        "Saved to Pictures/Kira · $name · ${(size / 1024).coerceAtLeast(1)} KB", ok = true,
                    )
                }
            } catch (e: Exception) {
                reportDownload("Download failed: ${e.javaClass.simpleName}", ok = false)
            } finally {
                tmp.delete()
            }
        }.start()
    }

    /**
     * Il salvataggio di un download **fatto dall'utente**, con la prova in mano.
     *
     * L'08/12/2026: «بيفشل يدوي … بيقلي الصوره نزلت بس مفيش تنزيل فعلي». Il
     * DownloadListener c'era, ma una pagina che salva da un `blob:` o da un
     * `data:` non lo chiama mai, e quando lo chiamava la scrittura falliva in
     * silenzio (solo logcat). Qui: si scrive, si controlla che il file esista e
     * non sia vuoto, e si dice **quello che e' successo** — anche quando e' un
     * no.
     */
    inner class PageDownloads {
        @JavascriptInterface
        fun save(dataBase64: String, mime: String, name: String): String =
            savePageBytes(dataBase64, mime, name)

        @JavascriptInterface
        fun failed(reason: String): String {
            reportDownload("Download failed: " + reason.take(160), ok = false)
            return "ok"
        }
    }

    private val lastDownloadAt = AtomicLong(0L)
    /** Lo user agent della pagina, letto sul main thread: i download corrono su un thread loro. */
    @Volatile
    private var pageUserAgent: String = ""
    private val downloadCount = AtomicInteger(0)

    private fun reportDownload(message: String, ok: Boolean) {
        Log.i(TAG, "download: $message")
        try {
            handler.post {
                android.widget.Toast.makeText(
                    appContext, message, if (ok) android.widget.Toast.LENGTH_SHORT
                    else android.widget.Toast.LENGTH_LONG,
                ).show()
            }
        } catch (e: Exception) {
            Log.w(TAG, "download toast failed", e)
        }
    }

    private fun safeDownloadName(raw: String, mime: String): String {
        val cleaned = raw.substringAfterLast('/').substringBefore('?').trim()
            .replace(Regex("""[\\/:*?"<>|\p{Cntrl}]"""), "_")
            .take(80)
        if (cleaned.isNotEmpty()) return cleaned
        val ext = when {
            mime.startsWith("image/") -> "." + mime.substringAfter("image/").substringBefore(';')
            mime == "application/pdf" -> ".pdf"
            else -> ""
        }
        return "kira-download-${System.currentTimeMillis()}$ext"
    }

    /** I byte che la pagina ha gia' in mano (`blob:`/`data:`): scritti e verificati. */
    private fun savePageBytes(dataBase64: String, mime: String, name: String): String {
        if (dataBase64.length > 40 * 1024 * 1024) {
            reportDownload("Download refused: it is larger than 40 MB", ok = false)
            return "too-big"
        }
        // Un tetto, perche' questa porta e' raggiungibile da qualunque frame.
        val now = System.currentTimeMillis()
        if (now - lastDownloadAt.get() > 30_000L) {
            lastDownloadAt.set(now)
            downloadCount.set(0)
        }
        if (downloadCount.incrementAndGet() > 5) {
            reportDownload("Download refused: too many at once", ok = false)
            return "rate-limited"
        }
        val bytes = try {
            android.util.Base64.decode(dataBase64, android.util.Base64.DEFAULT)
        } catch (e: Exception) {
            reportDownload("Download failed: the page sent bytes I could not read", ok = false)
            return "bad-base64"
        }
        if (bytes.isEmpty()) {
            reportDownload("Download failed: the page sent an empty file", ok = false)
            return "empty"
        }
        val isImage = bytes.size >= 8 && (
            bytes[0] == 0x89.toByte() && bytes[1] == 0x50.toByte() ||
                bytes[0] == 0xFF.toByte() && bytes[1] == 0xD8.toByte() ||
                bytes[0] == 0x47.toByte() && bytes[1] == 0x49.toByte()
            )
        val realMime = if (mime.isNotBlank()) mime else if (isImage) "image/png" else "application/octet-stream"
        return writeAndReport(bytes, realMime, safeDownloadName(name, realMime))
    }

    private fun writeAndReport(bytes: ByteArray, mime: String, name: String): String {
        val tmp = File(appContext.cacheDir, "kira-dl-${System.nanoTime()}")
        return try {
            tmp.outputStream().use { it.write(bytes) }
            val saved = KiraFilesBridge(appContext).export(tmp.absolutePath, name)
            if (saved.startsWith("Error")) {
                reportDownload("Download failed: " + saved.removePrefix("Error").trim().take(140), ok = false)
                "failed"
            } else {
                val kb = (bytes.size / 1024).coerceAtLeast(1)
                reportDownload("Saved to Pictures/Kira · $name · ${kb} KB", ok = true)
                "ok"
            }
        } catch (e: Exception) {
            reportDownload("Download failed: ${e.javaClass.simpleName}", ok = false)
            "failed"
        } finally {
            tmp.delete()
        }
    }

    /** Un nome leggibile per il file: dalla disposizione, o dall'URL. */
    private fun downloadName(disposition: String?, url: String, mime: String?): String {
        val fromHeader = Regex("""filename\*?=(?:UTF-8'')?"?([^";]+)"?""")
            .find(disposition ?: "")?.groupValues?.getOrNull(1)
        val raw = fromHeader
            ?: Uri.parse(url).lastPathSegment
            ?: "kira-download-${System.currentTimeMillis()}"
        val clean = raw.substringAfterLast('/').substringBefore('?').trim()
        val guessed = when {
            mime?.startsWith("image/") == true -> "." + mime.substringAfter("image/").substringBefore(';')
            mime == "application/pdf" -> ".pdf"
            else -> ""
        }
        return if (clean.contains('.') || guessed.isEmpty()) clean.ifEmpty { "kira-download" }
        else clean + guessed
    }

    /**
     * Esegue [js] e aspetta il valore **anche quando e' una Promise**.
     *
     * `evaluateJavascript` non aspetta: se lo script torna una Promise, la
     * callback riceve `{}` — la Promise serializzata, non il suo valore.
     * L'08/12/2026 questa e' la ragione per cui `save_image(page=true)` e
     * `blobBase64` non funzionavano: lo script girava, leggeva i byte, e al
     * ponte arrivava un oggetto vuoto che il lato Python leggeva come
     * «immagine vuota». Un IIFE sincrono (`copyCodeFromPage`) non aveva il
     * problema, ed e' per questo che copiare il codice funzionava e salvare
     * l'immagine no.
     *
     * Qui lo script scrive il suo esito in una variabile globale e la si
     * guarda finche' non c'e': un ciclo di letture, non un'attesa cieca.
     */
    private fun evaluateAwait(js: String, timeoutSeconds: Long): String {
        val slot = "kiraAwait" + System.nanoTime().toString(36)
        val name = "window." + slot
        val starter = "(function(){try{" +
            name + "=null;" +
            "Promise.resolve((" + js + ")).then(function(v){" +
            name + "=(typeof v==='string')?v:JSON.stringify(v);}," +
            "function(e){" + name + "=JSON.stringify({error:String(e)});});" +
            "return 'started';" +
            "}catch(e){" + name + "=JSON.stringify({error:String(e)});return 'threw';}})()"
        val started = unquote(evaluate(starter, timeoutSeconds))
        if (started.isEmpty()) return errorJson("the page did not run the script")
        val deadline = System.currentTimeMillis() + timeoutSeconds * 1000
        while (System.currentTimeMillis() < deadline) {
            val raw = unquote(
                evaluate("(function(){var v=" + name + ";return (v===null||v===undefined)?'':v;})()", 10L)
            )
            if (raw.isNotEmpty()) {
                evaluate("(function(){try{delete " + name + ";}catch(e){}return 'ok';})()", 5L)
                return raw
            }
            Thread.sleep(120L)
        }
        return errorJson("the page did not finish reading within ${timeoutSeconds}s")
    }

    // ------------------------------------------------------------ CDP

    /** La lista dei target della WebView: la scelta la fa il lato Python. */
    fun cdpTargets(): String = try {
        val conn = BrowserCdp(log = { KiraLog.write(appContext, it) })
        val listing = conn.listTargets()
        try {
            JSONObject().put("targets", JSONTokener(listing).nextValue()).toString()
        } catch (e: Exception) {
            listing
        }
    } catch (e: Exception) {
        BrowserCdp.errorJson("the devtools socket did not answer: ${e.javaClass.simpleName}")
    }

    /** L'indirizzo che la WebView del browser sta mostrando: e' il metro della scelta. */
    fun browserUrl(): String = try {
        JSONObject().put("url", currentUrlAndTitle().first).toString()
    } catch (e: Exception) {
        JSONObject().put("url", "").toString()
    }

    /**
     * Si aggancia al target scelto dal lato Python.
     *
     * Risponde **JSON come ogni altro metodo del ponte**: un ``""`` di successo
     * il 12/12 e' stato letto dal lato Python come «il ponte non ha risposto»,
     * e il motore e' stato buttato via subito dopo un aggancio riuscito — tre
     * volte in un minuto nel suo registro. ``page`` e' l'indirizzo che la
     * pagina mostra: senza, chi legge il registro non sa a cosa si e'
     * agganciato, e nel registro del 12/12 c'era ``ok page=`` e basta.
     */
    fun cdpAttach(path: String, pageUrl: String = ""): String {
        val existing = cdp
        if (existing != null && existing.isAlive() && existing.path == path) {
            return JSONObject().put("ok", true).put("page", existing.pageUrl).toString()
        }
        cdpClose()
        val fresh = BrowserCdp(log = { KiraLog.write(appContext, it) })
        val why = fresh.attach(path)
        fresh.pageUrl = pageUrl
        val pid = android.os.Process.myPid()
        KiraLog.write(
            appContext,
            "cdp attach pid=" + pid + " socket=webview_devtools_remote_" + pid + " path=" + path +
                " -> " + (if (why.isEmpty()) "ok page=" + pageUrl else why),
        )
        if (why.isNotEmpty()) {
            fresh.close()
            return JSONObject().put("ok", false).put("why", why).toString()
        }
        cdp = fresh
        return JSONObject().put("ok", true).put("page", pageUrl).toString()
    }

    /**
     * Il protocollo DevTools, se questa WebView lo espone.
     *
     * Torna "" quando la strada c'e', altrimenti la ragione concreta. Chi
     * chiama non ritenta: se non c'e', si resta sul motore JS di sempre e
     * l'utente non vede differenza.
     */
    fun cdpReady(): String {
        val existing = cdp
        if (existing != null && existing.isAlive()) return ""
        val fresh = BrowserCdp(log = { KiraLog.write(appContext, it) })
        val why = fresh.connect()
        val pid = android.os.Process.myPid()
        KiraLog.write(
            appContext,
            "cdp connect pid=" + pid + " socket=webview_devtools_remote_" + pid + " -> " +
                (if (why.isEmpty()) "ok page=" + fresh.pageUrl else why),
        )
        if (why.isNotEmpty()) {
            fresh.close()
            return why
        }
        cdp = fresh
        return ""
    }

    /**
     * Lo stato in JSON: `{"ok": true}` oppure `{"ok": false, "why": "..."}`.
     *
     * JSON e non una stringa nuda perche' il lato Python decodifica sempre un
     * oggetto: una frase sciolta diventava «risposta indecifrabile dal ponte».
     */
    fun cdpStatus(): String = try {
        val why = cdpReady()
        JSONObject().put("ok", why.isEmpty()).put("why", why).toString()
    } catch (e: Exception) {
        JSONObject().put("ok", false).put("why", e.javaClass.simpleName).toString()
    }

    /** Una chiamata CDP sola. Torna il `result` in JSON, o `{"error": …}`. */
    fun cdpCall(method: String, paramsJson: String, timeoutSeconds: Long = 20L): String {
        var out = cdpCallOnce(method, paramsJson, timeoutSeconds)
        if (isClosedError(out)) {
            // Il comando non e' mai partito (il link era chiuso): rifarlo non
            // tocca due volte la pagina. Si riapre la connessione, si riRisolve
            // il target con /json/list e si riprova una volta.
            KiraLog.write(appContext, "cdp: link was closed, reconnecting and retrying " + method)
            cdpClose()
            out = cdpCallOnce(method, paramsJson, timeoutSeconds)
            KiraLog.write(
                appContext,
                "cdp: retry " + method + " " + (if (isClosedError(out)) "failed again" else "answered"),
            )
        }
        return out
    }

    private fun cdpCallOnce(method: String, paramsJson: String, timeoutSeconds: Long): String {
        val why = cdpReady()
        if (why.isNotEmpty()) return BrowserCdp.errorJson(why)
        val conn = cdp ?: return BrowserCdp.errorJson("no devtools connection")
        return conn.call(method, paramsJson, timeoutSeconds * 1000)
    }

    /** Il comando non e' arrivato al socket: rifarlo e' sicuro, non tocca la pagina. */
    private fun isClosedError(json: String): Boolean =
        json.contains("the devtools connection is closed")

    /**
     * Piu' comandi CDP in **un solo giro**.
     *
     * E' la ragione per cui questa strada e' veloce: dove sta l'elemento, cosa
     * c'e' sopra e il tocco sono tre comandi e un solo viaggio.
     */
    fun cdpBatch(callsJson: String, timeoutSeconds: Long = 20L): String {
        val first = cdpBatchOnce(callsJson, timeoutSeconds)
        if (isClosedError(first)) {
            KiraLog.write(appContext, "cdp: link was closed, reconnecting and retrying a batch")
            cdpClose()
            val again = cdpBatchOnce(callsJson, timeoutSeconds)
            KiraLog.write(
                appContext,
                "cdp: retry batch " + (if (isClosedError(again)) "failed again" else "answered"),
            )
            return again
        }
        return first
    }

    private fun cdpBatchOnce(callsJson: String, timeoutSeconds: Long): String {
        val why = cdpReady()
        if (why.isNotEmpty()) return BrowserCdp.errorJson(why)
        val conn = cdp ?: return BrowserCdp.errorJson("no devtools connection")
        // Avvolto in un oggetto: Python decodifica un dict, e un array nudo
        // diventava «risposta inattesa dal ponte».
        val answers = conn.batch(callsJson, timeoutSeconds * 1000)
        return try {
            JSONObject().put("answers", JSONTokener(answers).nextValue()).toString()
        } catch (e: Exception) {
            BrowserCdp.errorJson("the batch answered with something unreadable")
        }
    }

    /** L'indirizzo che i devtools dicono di avere davanti, o "". */
    fun cdpUrl(): String = cdp?.pageUrl ?: ""

    /** Chiude la connessione: una pagina nuova ne apre un'altra. */
    fun cdpClose() {
        cdp?.close()
        cdp = null
    }

    /**
     * I byte di un `blob:` **della pagina**, in base64.
     *
     * Un `blob:` non e' un file su un server: esiste solo dentro la pagina che
     * l'ha creato (Gemini tiene cosi' l'immagine generata), e scaricarlo da
     * fuori fallisce per progetto. Si legge dentro la pagina e si porta fuori
     * come byte: e' l'unico modo perche' quell'immagine arrivi sul telefono.
     */
    fun blobBase64(url: String, timeoutSeconds: Long = DEFAULT_TIMEOUT_SECONDS): String {
        val js = """(async () => {
          try {
            const r = await fetch(${quote(url)});
            const b = await r.blob();
            const buf = new Uint8Array(await b.arrayBuffer());
            let s = '';
            for (let i = 0; i < buf.length; i += 0x8000) {
              s += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
            }
            return JSON.stringify({mime: b.type || '', size: buf.length, data: btoa(s)});
          } catch (e) {
            return JSON.stringify({error: String(e)});
          }
        })()"""
        return evaluateAwait(js, timeoutSeconds)
    }

    /**
     * L'immagine che si vede nella pagina, **senza premere niente**.
     *
     * Il pulsante «scarica» di Gemini sta sotto un velo: un dito non lo prende,
     * e una WebView non e' un dito (detto l'08/12/2026). Qui non si preme
     * niente: si guarda la pagina, si prende l'immagine piu' grande che c'e'
     * (`img` o `canvas`) e se ne leggono i byte **da dentro la pagina**. Le
     * tre strade, nell'ordine:
     *
     * 1. `canvas` — `toDataURL`: e' cosi' che molte pagine generano l'immagine;
     * 2. `img` con `data:` — i byte sono gia' nella stringa;
     * 3. `img` con `blob:` o un indirizzo — `fetch` dentro la pagina;
     * 4. se `fetch` non passa (CORS), l'immagine si ridisegna in un canvas e si
     *    esporta: e' la stessa cosa che fa il tasto destro di un browser.
     *
     * Torna JSON con `mime`, `data` (base64), `w`, `h` e `kind`.
     */
    fun grabPageImage(timeoutSeconds: Long = DEFAULT_TIMEOUT_SECONDS): String {
        val js = """(async () => {
          const seen = (el) => {
            try { const r = el.getBoundingClientRect(); return r.width * r.height > 0; }
            catch (e) { return false; }
          };
          const cands = [];
          for (const img of Array.from(document.querySelectorAll('img'))) {
            const w = img.naturalWidth || img.width || 0;
            const h = img.naturalHeight || img.height || 0;
            if (w >= 32 && h >= 32) cands.push({kind: 'img', el: img, w: w, h: h, seen: seen(img)});
          }
          for (const cv of Array.from(document.querySelectorAll('canvas'))) {
            if (cv.width >= 32 && cv.height >= 32) {
              cands.push({kind: 'canvas', el: cv, w: cv.width, h: cv.height, seen: seen(cv)});
            }
          }
          if (!cands.length) return JSON.stringify({error: 'no image or canvas on this page'});
          // Prima quella che si vede davvero, poi la piu' grande: una miniatura
          // nascosta non e' l'immagine che l'utente sta guardando.
          cands.sort((a, b) => ((b.seen ? 1 : 0) - (a.seen ? 1 : 0)) || ((b.w * b.h) - (a.w * a.h)));
          const best = cands[0];
          const out = {w: best.w, h: best.h, kind: best.kind};
          const b64 = (bytes) => {
            let s = '';
            for (let i = 0; i < bytes.length; i += 0x8000) {
              s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
            }
            return btoa(s);
          };
          const fromCanvas = () => {
            const cv = document.createElement('canvas');
            cv.width = best.w;
            cv.height = best.h;
            cv.getContext('2d').drawImage(best.el, 0, 0, best.w, best.h);
            return cv.toDataURL('image/png');
          };
          const src = best.kind === 'img' ? (best.el.currentSrc || best.el.src || '') : '';
          try {
            if (best.kind === 'canvas') {
              const url = best.el.toDataURL('image/png');
              out.mime = 'image/png';
              out.data = url.split(',')[1];
              return JSON.stringify(out);
            }
            if (src.indexOf('data:') === 0) {
              out.mime = src.slice(5, src.indexOf(';'));
              out.data = src.split(',')[1];
              return JSON.stringify(out);
            }
            let fetchWhy = '';
            if (src) {
              try {
                const r = await fetch(src);
                if (!r.ok) throw new Error('HTTP ' + r.status);
                const b = await r.blob();
                const buf = new Uint8Array(await b.arrayBuffer());
                if (!buf.length) throw new Error('the address returned 0 bytes');
                out.mime = b.type || 'image/png';
                out.data = b64(buf);
                return JSON.stringify(out);
              } catch (e) { fetchWhy = String(e); }
            }
            try {
              const url = fromCanvas();
              out.mime = 'image/png';
              out.data = url.split(',')[1];
              return JSON.stringify(out);
            } catch (e) {
              // Canvas «sporco»: i byte dell'immagine non sono leggibili da
              // questa pagina (CORS). Non e' un vicolo cieco: l'indirizzo si
              // puo' prendere per un'altra strada, e va detto, non ritentato.
              out.error = 'the page would not hand over the bytes: ' +
                (fetchWhy || '') + ' / canvas: ' + String(e);
              if (src) out.url = src;
              return JSON.stringify(out);
            }
          } catch (e) {
            return JSON.stringify({error: String(e), url: src || undefined});
          }
        })()"""
        return evaluateAwait(js, timeoutSeconds)
    }

    /**
     * Copia **dagli appunti del telefono** il codice che sta nella pagina.
     *
     * Il pulsante «copia» di AI Studio chiama `navigator.clipboard` dentro la
     * pagina, e in una WebView che non ha il fuoco quella chiamata fallisce
     * anche con i permessi concessi (08/12/2026). Qui non si preme niente: si
     * legge il testo del blocco di codice dalla pagina e lo si mette negli
     * appunti di Android dal lato Kotlin, che il fuoco non lo chiede.
     *
     * Il testo si prende dal blocco piu' grande — `pre` o `code` — perche' e'
     * quello che l'utente sta guardando; la risposta dice quanti caratteri sono
     * e le prime righe, cosi' il modello puo' dire cosa ha copiato senza
     * incollarlo nel suo contesto.
     */
    fun copyCodeFromPage(timeoutSeconds: Long = DEFAULT_TIMEOUT_SECONDS): String {
        val js = """(() => {
          const nodes = Array.from(document.querySelectorAll('pre, code, [class*="code"]'));
          let best = '';
          for (const n of nodes) {
            const t = (n.innerText || n.textContent || '').trim();
            if (t.length > best.length) best = t;
          }
          if (!best) return JSON.stringify({error: 'no code block on this page'});
          return JSON.stringify({chars: best.length, text: best});
        })()"""
        val raw = unquote(evaluate(js, timeoutSeconds))
        val parsed = try {
            org.json.JSONObject(raw)
        } catch (e: Exception) {
            return errorJson("could not read the code from the page")
        }
        if (parsed.has("error")) return errorJson(parsed.optString("error"))
        val text = parsed.optString("text")
        if (text.isEmpty()) return errorJson("the code block on this page is empty")
        return try {
            val clip = appContext.getSystemService(android.content.Context.CLIPBOARD_SERVICE)
                as android.content.ClipboardManager
            clip.setPrimaryClip(android.content.ClipData.newPlainText("Kira", text))
            Log.i(TAG, "Copied ${text.length} chars from the page")
            org.json.JSONObject()
                .put("ok", true)
                .put("chars", text.length)
                .put("preview", text.take(400))
                // Il testo intero torna in Python: la copia sul telefono ne tiene
                // una sola e la pagina la sovrascrive, quella negli appunti di
                // Kira no (v. clipboard.py).
                .put("text", text)
                .toString()
        } catch (e: Exception) {
            errorJson("could not put it on the clipboard: ${e.javaClass.simpleName}")
        }
    }

    /** `evaluateJavascript` risponde con un letterale JSON: qui si scioglie. */
    private fun unquote(raw: String): String = try {
        val value = org.json.JSONTokener(raw).nextValue()
        if (value is String) value else raw
    } catch (e: Exception) {
        raw
    }

    /**
     * Apre l'indirizzo nel **Chrome del telefono**, non nella nostra WebView.
     *
     * Serve ai siti che dentro una WebView non funzionano: Google risponde
     * «permesso negato» ad AI Studio e ai flussi di accesso, e non c'e' niente
     * che possiamo fare nella pagina per convincerlo. Non e' un ripiego da
     * nascondere: e' la strada che funziona sempre, e l'utente la vede (Chrome
     * si apre davanti a lui, con il suo account gia' dentro).
     *
     * `package` vuoto: se Chrome c'e' si apre Chrome, altrimenti il browser di
     * sistema. L'`Intent` e' esplicito nel chiedere una scheda nuova
     * (`NEW_TASK`), cosi' non torna sopra la nostra app nel task sbagliato.
     */
    fun openInChrome(url: String): String = MainHop.call(
        5_000L, errorJson("the main thread did not answer"), TAG, runLate = true,
    ) {
        val target = url.trim()
        if (target.isEmpty()) return@call errorJson("no address to open")
        val ctx = appContext
        val intent = Intent(Intent.ACTION_VIEW, Uri.parse(target))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        val chrome = ctx.packageManager.getLaunchIntentForPackage("com.android.chrome")
        if (chrome != null) intent.setPackage("com.android.chrome")
        try {
            ctx.startActivity(intent)
            Log.i(TAG, "Handed to Chrome: $target")
            """{"ok":true,"browser":"chrome","url":${quote(target)}}"""
        } catch (e: Exception) {
            // Nessun Chrome: si riprova senza il pacchetto fissato, cosi' si apre
            // il browser che c'e'.
            try {
                ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(target))
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                """{"ok":true,"browser":"system","url":${quote(target)}}"""
            } catch (again: Exception) {
                errorJson("no browser could open that address: ${again.javaClass.simpleName}")
            }
        }
    }

    /**
     * Mostra la pagina a schermo intero: la stessa WebView, non interattiva.
     * Torna una frase per il modello; il tocco resta all'agente.
     */
    fun watch(): String = MainHop.call(
        5_000L, errorJson("the main thread did not answer"), TAG, runLate = true,
    ) {
        val wv = webView ?: return@call errorJson("no browser session is open")
        KiraWatch.target = wv
        KiraWatch.bridge = this
        val ctx = wv.context.applicationContext
        ctx.startActivity(
            Intent(ctx, KiraWatchActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        )
        """{"ok":true}"""
    }

    /** Chiude la vista a schermo intero, se e' aperta. */
    fun unwatch(): String = MainHop.call(
        5_000L, errorJson("the main thread did not answer"), TAG, runLate = true,
    ) {
        KiraWatch.activity?.finish()
        """{"ok":true}"""
    }

    /**
     * Apre la schermata del browser **per l'utente**: tocchi accesi, barra
     * dell'indirizzo, accesso una volta. Se non c'e' una sessione la crea (a
     * pagina vuota, o su [url]).
     */
    fun showForUser(url: String): String = MainHop.call(
        8_000L, errorJson("the main thread did not answer"), TAG, runLate = true,
    ) {
        ensureWebViewOnMain()
        val wv = webView ?: return@call errorJson(
            "the browser could not start: the phone's WebView is missing or updating"
        )
        if (url.isNotBlank()) {
            val uri = Uri.parse(url)
            if (isBlockedLiteral(uri)) return@call errorJson("address not allowed")
            if (uri.scheme != "http" && uri.scheme != "https") {
                return@call errorJson("only http and https addresses")
            }
        }
        KiraWatch.target = wv
        KiraWatch.bridge = this
        if (url.isNotBlank()) wv.loadUrl(url)
        if (KiraWatch.activity == null) {
            val ctx = wv.context.applicationContext
            ctx.startActivity(
                Intent(ctx, KiraWatchActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
        }
        """{"ok":true}"""
    }

    /** Vero mentre la schermata del browser e' aperta su questa sessione. */
    fun isScreenOpen(): Boolean =
        KiraWatch.activity != null && KiraWatch.bridge === this

    /**
     * L'utente ridà il controllo a Kira: il perimetro riparte dal dominio dove
     * e' arrivato (la pagina dopo l'accesso), non da quello vecchio. Main thread.
     */
    fun userHandedBack() {
        val host = webView?.url?.let { Uri.parse(it).host }
        scopeDomain.set(host?.let { registrable(it) })
        lastBlocked.set(null)
    }

    /** Dimentica gli accessi: cookie e storage del browser principale. */
    fun clearSavedSignIns(): String = MainHop.call(
        10_000L, errorJson("the main thread did not answer"), TAG, runLate = true,
    ) {
        val p = profile ?: if (persistent &&
            WebViewFeature.isFeatureSupported(WebViewFeature.MULTI_PROFILE)
        ) {
            ProfileStore.getInstance().getOrCreateProfile(profileName)
        } else {
            null
        }
        if (p == null) return@call errorJson("this phone's WebView cannot keep separate sign-ins")
        try {
            p.cookieManager.removeAllCookies(null)
            p.cookieManager.flush()
            p.webStorage.deleteAllData()
            webView?.clearCache(true)
            """{"ok":true}"""
        } catch (e: Exception) {
            Log.e(TAG, "Sign-in wipe failed", e)
            errorJson("could not clear: ${e.message}")
        }
    }

    fun copyStart(timeoutSeconds: Long = DEFAULT_TIMEOUT_SECONDS): String =
        runAgent("""{"op":"copyStart"}""", timeoutSeconds)

    fun copyRead(timeoutSeconds: Long = DEFAULT_TIMEOUT_SECONDS): String =
        runAgent("""{"op":"copyRead"}""", timeoutSeconds)

    private fun quote(s: String): String = org.json.JSONObject.quote(s)

    /** `{"error":"…"}`, la risposta che Python legge come un fallimento. */
    private fun errorJson(message: String): String = """{"error":${quote(message)}}"""
}
