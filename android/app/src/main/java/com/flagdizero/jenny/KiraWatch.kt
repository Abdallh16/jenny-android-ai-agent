package com.flagdizero.jenny

import android.app.Activity
import android.app.AlertDialog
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
import android.widget.Toast
import java.net.URLEncoder

/**
 * Lo stato condiviso fra il browser di Kira e la schermata che lo mostra.
 *
 * La schermata ha due modi, e a guidare e' sempre uno solo:
 *
 * - **Kira guida** (`userDriving == false`): la pagina si vede dal vivo e non
 *   prende tocchi, perche' un dito che clicca a meta' di un passo la farebbe
 *   deragliare. E' il vecchio `browser_watch`.
 * - **Guidi tu** (`userDriving == true`): i tocchi arrivano alla pagina, ci si
 *   accede una volta e i cookie restano (il browser principale ha un profilo
 *   che sopravvive alla chiusura). Gli strumenti `browser_*` di Kira rispondono
 *   che sta guidando l'utente, finche' non le si ridà il controllo.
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

    /** Vero se a guidare e' l'utente: gli strumenti dell'agente aspettano. */
    @Volatile
    var userDriving: Boolean = false
}

class KiraWatchActivity : Activity() {

    private var shown: WebView? = null
    private lateinit var urlField: EditText
    private lateinit var modeLabel: TextView
    private lateinit var modeButton: Button
    private lateinit var bar: LinearLayout
    private lateinit var chip: TextView
    private val handler = Handler(Looper.getMainLooper())

    private val pollUrl = object : Runnable {
        override fun run() {
            val view = shown ?: return
            if (!urlField.hasFocus()) {
                val current = view.url.orEmpty()
                if (current.isNotEmpty() && urlField.text.toString() != current) {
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
        modeLabel = TextView(this).apply {
            setTextColor(Color.WHITE)
            textSize = 13f
        }
        modeButton = Button(this).apply {
            textSize = 12f
            setOnClickListener { setDriving(!KiraWatch.userDriving) }
        }
        val full = textButton(getString(R.string.kira_br_full)) { setBarVisible(false) }
        val signOut = textButton(getString(R.string.kira_br_signout)) { confirmSignOut() }
        val close = textButton(getString(R.string.kira_watch_close)) { finish() }

        val top = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            addView(urlField, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        }
        val bottom = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            addView(modeLabel, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            addView(modeButton)
            addView(full)
            addView(signOut)
            addView(close)
        }
        bar = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.argb(235, 0, 0, 0))
            setPadding(dp(12), dp(4), dp(8), dp(4))
            addView(top)
            addView(bottom)
        }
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
        applyMode()
        if (KiraWatch.userDriving && view.url.isNullOrEmpty()) {
            urlField.requestFocus()
            handler.postDelayed({
                (getSystemService(INPUT_METHOD_SERVICE) as? InputMethodManager)
                    ?.showSoftInput(urlField, InputMethodManager.SHOW_IMPLICIT)
            }, 300L)
        }
        handler.post(pollUrl)
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    private fun textButton(label: String, onClick: () -> Unit): Button =
        Button(this).apply {
            text = label
            textSize = 12f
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

    /** Un indirizzo, o delle parole da cercare. */
    private fun go(raw: String) {
        val view = shown ?: return
        val typed = raw.trim()
        if (typed.isEmpty()) return
        val target = when {
            typed.startsWith("http://") || typed.startsWith("https://") -> typed
            !typed.contains(' ') && typed.contains('.') -> "https://$typed"
            else -> "https://duckduckgo.com/?q=" + URLEncoder.encode(typed, "UTF-8")
        }
        // La guardia sugli indirizzi privati resta accesa anche qui: la applica
        // il `WebViewClient` della sessione, non questa schermata.
        view.loadUrl(target)
        urlField.clearFocus()
        (getSystemService(INPUT_METHOD_SERVICE) as? InputMethodManager)
            ?.hideSoftInputFromWindow(urlField.windowToken, 0)
    }

    /** Chi guida: [user] vero = l'utente, falso = Kira. */
    private fun setDriving(user: Boolean) {
        if (KiraWatch.userDriving == user) return
        KiraWatch.userDriving = user
        if (!user) {
            // Il perimetro riparte dalla pagina dove l'utente e' arrivato.
            KiraWatch.bridge?.userHandedBack()
        }
        applyMode()
    }

    private fun applyMode() {
        val view = shown ?: return
        val user = KiraWatch.userDriving
        if (user) {
            view.isClickable = true
            view.isFocusable = true
            view.isFocusableInTouchMode = true
            view.setOnTouchListener(null)
            modeLabel.text = getString(R.string.kira_br_you)
            modeButton.text = getString(R.string.kira_br_give)
            urlField.isEnabled = true
        } else {
            // Non interattiva: il dito non arriva alla pagina, e nemmeno il fuoco.
            view.isClickable = false
            view.isFocusable = false
            view.isFocusableInTouchMode = false
            view.clearFocus()
            view.setOnTouchListener { _, _ -> true }
            modeLabel.text = getString(R.string.kira_watch_title)
            modeButton.text = getString(R.string.kira_br_take)
            urlField.isEnabled = false
        }
    }

    private fun confirmSignOut() {
        AlertDialog.Builder(this)
            .setTitle(R.string.kira_br_signout_title)
            .setMessage(R.string.kira_br_signout_body)
            .setPositiveButton(R.string.kira_br_signout_yes) { _, _ ->
                val ok = KiraWatch.bridge?.clearSavedSignIns()?.contains("\"ok\":true") == true
                Toast.makeText(
                    this,
                    if (ok) R.string.kira_br_signed_out else R.string.kira_br_signout_failed,
                    Toast.LENGTH_SHORT,
                ).show()
            }
            .setNegativeButton(R.string.kira_br_signout_no, null)
            .show()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        val view = shown
        if (KiraWatch.userDriving && view != null && view.canGoBack()) {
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
        if (KiraWatch.userDriving) {
            KiraWatch.userDriving = false
            KiraWatch.bridge?.userHandedBack()
        }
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
        const val BAR_HEIGHT_DP = 100
    }
}
