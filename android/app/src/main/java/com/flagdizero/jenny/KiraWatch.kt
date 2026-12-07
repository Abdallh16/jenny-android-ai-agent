package com.flagdizero.jenny

import android.app.Activity
import android.graphics.Color
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.webkit.WebView
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView

/**
 * Lo stato condiviso fra il browser di Kira e la schermata che lo mostra.
 *
 * Un modo solo, dal 7/12/2026. La schermata e' la pagina con la barra
 * dell'indirizzo: i tocchi arrivano sempre alla pagina (ci si accede una volta e
 * i cookie restano), e gli strumenti `browser_*` funzionano sempre, senza
 * chiedere il permesso a un interruttore. Il vecchio "chi guida" a due stati
 * chiedeva all'utente una cosa che non gli serviva e tornava su a ogni tocco.
 *
 * Il recinto dei domini resta, ma mentre la schermata e' aperta non blocca la
 * navigazione dell'utente: quando si chiude, il perimetro riparte dalla pagina
 * dove e' arrivato (`userHandedBack`).
 */
object KiraWatch {
    /** La pagina da mostrare, se una sessione e' aperta. */
    @Volatile
    var target: WebView? = null

    /** La sessione a cui appartiene [target], per ridarle il controllo. */
    @Volatile
    var bridge: JennyBrowserBridge? = null

    /** L'Activity aperta, per poterla chiudere da fuori (browser_close). */
    @Volatile
    var activity: KiraWatchActivity? = null

    /** Vero mentre la schermata e' aperta su questa sessione. */
    fun screenOpen(): Boolean = activity != null && bridge != null
}

class KiraWatchActivity : Activity() {

    private var shown: WebView? = null
    private lateinit var urlField: EditText
    private lateinit var bar: LinearLayout
    private lateinit var chip: TextView
    private val handler = Handler(Looper.getMainLooper())

    private val pollUrl = object : Runnable {
        override fun run() {
            val view = shown ?: return
            if (!urlField.hasFocus()) {
                val current = view.url.orEmpty()
                // `about:blank` e' la pagina d'avvio: scriverla nel campo
                // indirizzo sarebbe rumore, e non e' un posto dove si va.
                if (current.isNotEmpty() && !current.startsWith("about:") &&
                    urlField.text.toString() != current
                ) {
                    urlField.setText(current)
                }
            }
            handler.postDelayed(this, 700L)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val view = KiraWatch.target
        if (view == null) {
            finish()
            return
        }
        shown = view
        KiraWatch.activity = this

        val root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }

        (view.parent as? ViewGroup)?.removeView(view)
        view.visibility = View.VISIBLE
        // Le immagini, spente nella sessione nascosta per non pagare banda che
        // nessuno vede, qui si accendono: e' l'unico posto in cui la pagina si
        // vede davvero.
        view.settings.loadsImagesAutomatically = true
        root.addView(
            view,
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT,
            ).apply { topMargin = dp(BAR_HEIGHT_DP) },
        )

        urlField = EditText(this).apply {
            setSingleLine(true)
            hint = getString(R.string.kira_br_url_hint)
            setTextColor(Color.WHITE)
            setHintTextColor(Color.LTGRAY)
            textSize = 14f
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            imeOptions = EditorInfo.IME_ACTION_GO
            setOnEditorActionListener { _, actionId, _ ->
                if (actionId == EditorInfo.IME_ACTION_GO) {
                    go(text.toString())
                    true
                } else {
                    false
                }
            }
        }
        // Simboli, non parole: su un 360dp due etichette tradotte accanto al
        // campo indirizzo si troncavano a metà parola (visto sul suo telefono
        // il 7/12/2026, «إنت اللي…»). Un glifo non ha una lingua e non ha una
        // larghezza che dipende dalla traduzione.
        val full = glyphButton("\u26F6", getString(R.string.kira_br_full)) { setBarVisible(false) }
        val close = glyphButton("\u2715", getString(R.string.kira_watch_close)) { finish() }

        val top = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            addView(urlField, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        }
        top.addView(full)
        top.addView(close)
        bar = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.argb(235, 0, 0, 0))
            setPadding(dp(12), dp(4), dp(8), dp(4))
            addView(top)
        }
        // Una riga sola, piccola: il browser è acceso o no. E' la stessa
        // domanda dell'interruttore in Impostazioni, e averla qui evita che la
        // schermata sembri un'altra cosa da configurare.
        bar.addView(TextView(this).apply {
            text = getString(R.string.kira_br_on)
            setTextColor(Color.LTGRAY)
            textSize = 11f
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
        })
        root.addView(
            bar,
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                dp(BAR_HEIGHT_DP),
                Gravity.TOP,
            ),
        )

        chip = TextView(this).apply {
            text = "\u2922"
            setTextColor(Color.WHITE)
            textSize = 20f
            gravity = Gravity.CENTER
            setBackgroundColor(Color.argb(160, 0, 0, 0))
            visibility = View.GONE
            contentDescription = getString(R.string.kira_br_exit_full)
            setOnClickListener { setBarVisible(true) }
        }
        root.addView(
            chip,
            FrameLayout.LayoutParams(dp(44), dp(44), Gravity.TOP or Gravity.END),
        )

        setContentView(root)
        // Pagina vuota all'apertura: si comincia dall'indirizzo, non da un motore
        // di ricerca che nessuno ha scelto. E vuota *scura*: un foglio bianco
        // sembrava la pagina di ricerca che lui non voleva.
        if (view.url.isNullOrEmpty()) {
            // La pagina d'avvio e' Google, non un foglio bianco con un invito a
            // cercare: e' la stessa ricerca che fa la barra, e non ha sorprese.
            view.loadUrl("https://www.google.com/")
            urlField.requestFocus()
            handler.postDelayed({
                (getSystemService(INPUT_METHOD_SERVICE) as? InputMethodManager)
                    ?.showSoftInput(urlField, InputMethodManager.SHOW_IMPLICIT)
            }, 300L)
        }
        handler.post(pollUrl)
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    /** Un pulsante quadrato da 40dp con un solo simbolo: niente da troncare. */
    private fun glyphButton(glyph: String, label: String, onClick: () -> Unit): Button =
        Button(this).apply {
            text = glyph
            textSize = 16f
            contentDescription = label
            setPadding(0, 0, 0, 0)
            minWidth = 0
            minimumWidth = 0
            layoutParams = LinearLayout.LayoutParams(dp(40), dp(40))
            setOnClickListener { onClick() }
        }

    /** Piu' spazio alla pagina: la barra sparisce e resta un pulsante per riaverla. */
    private fun setBarVisible(visible: Boolean) {
        bar.visibility = if (visible) View.VISIBLE else View.GONE
        chip.visibility = if (visible) View.GONE else View.VISIBLE
        val view = shown ?: return
        (view.layoutParams as? FrameLayout.LayoutParams)?.let {
            it.topMargin = if (visible) dp(BAR_HEIGHT_DP) else 0
            view.layoutParams = it
        }
    }

    /** Un indirizzo. Le parole non sono una ricerca: nessun motore di terzi. */
    private fun go(raw: String) {
        val view = shown ?: return
        val typed = raw.trim()
        if (typed.isEmpty()) return
        val target = when {
            typed.startsWith("http://") || typed.startsWith("https://") -> typed
            !typed.contains(' ') && typed.contains('.') -> "https://$typed"
            // Le parole sono una ricerca, e la ricerca e' Google: il 7/12/2026
            // qui partiva DuckDuckGo, che l'utente non ha mai scelto.
            else -> "https://www.google.com/search?q=" + android.net.Uri.encode(typed)
        }
        // La guardia sugli indirizzi privati resta accesa anche qui: la applica
        // il `WebViewClient` della sessione, non questa schermata.
        view.loadUrl(target)
        urlField.clearFocus()
        (getSystemService(INPUT_METHOD_SERVICE) as? InputMethodManager)
            ?.hideSoftInputFromWindow(urlField.windowToken, 0)
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        val view = shown
        if (view != null && view.canGoBack()) {
            view.goBack()
        } else {
            @Suppress("DEPRECATION")
            super.onBackPressed()
        }
    }

    override fun onDestroy() {
        handler.removeCallbacksAndMessages(null)
        val view = shown
        shown = null
        if (KiraWatch.activity === this) KiraWatch.activity = null
        // Il perimetro riparte da dove l'utente e' arrivato, non da dov'era.
        KiraWatch.bridge?.userHandedBack()
        if (view != null) {
            (view.parent as? ViewGroup)?.removeView(view)
            view.setOnTouchListener(null)
            view.isClickable = true
            view.isFocusable = true
            // Si torna nascosta: le immagini tornano spente, come le lascia la
            // sessione quando nessuno guarda.
            view.settings.loadsImagesAutomatically = false
            view.visibility = View.GONE
        }
        super.onDestroy()
    }

    private companion object {
        // Due righe: campo indirizzo (48dp di default di un EditText) piu' la
        // riga di stato a 11sp, piu' il padding. A 56 la seconda riga finiva
        // sotto il bordo della barra, cioe' non si vedeva affatto.
        const val BAR_HEIGHT_DP = 72
    }
}
