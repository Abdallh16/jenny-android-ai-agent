package com.flagdizero.jenny

import android.app.Activity
import android.graphics.Color
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.webkit.WebView
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView

/**
 * La pagina che Kira sta guardando, a schermo intero.
 *
 * Non e' un secondo browser: e' **la stessa** WebView della sessione, spostata
 * qui per il tempo in cui la si guarda. Chi la guarda non la tocca — i tocchi
 * li consuma questa Activity, perche' la pagina la guida l'agente e un dito
 * che clicca a meta' di un passo la farebbe deragliare. Le immagini, spente
 * nella sessione nascosta per non pagare banda che nessuno vede, qui si
 * accendono: e' l'unico posto in cui la pagina si vede davvero.
 *
 * Senza questa vista la sessione non si vede da nessuna parte: la WebView vive
 * staccata da ogni finestra, e un utente che chiede «fammi vedere» non aveva
 * niente da guardare.
 */
object KiraWatch {
    /** La pagina da mostrare, se una sessione e' aperta. */
    @Volatile
    var target: WebView? = null

    /** L'Activity aperta, per poterla chiudere da fuori (browser_close). */
    @Volatile
    var activity: KiraWatchActivity? = null
}

class KiraWatchActivity : Activity() {

    private var shown: WebView? = null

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
        view.settings.loadsImagesAutomatically = true
        // Non interattiva: il dito non arriva alla pagina, e nemmeno il fuoco.
        view.isClickable = false
        view.isFocusable = false
        view.isFocusableInTouchMode = false
        view.setOnTouchListener { _, _ -> true }
        root.addView(
            view,
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT,
            ),
        )

        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.argb(200, 0, 0, 0))
            setPadding(28, 22, 28, 22)
        }
        val title = TextView(this).apply {
            text = getString(R.string.kira_watch_title)
            setTextColor(Color.WHITE)
            textSize = 15f
        }
        val close = TextView(this).apply {
            text = getString(R.string.kira_watch_close)
            setTextColor(Color.WHITE)
            textSize = 15f
            setPadding(24, 8, 8, 8)
            setOnClickListener { finish() }
        }
        bar.addView(title, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        bar.addView(close, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT))

        root.addView(
            bar,
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP,
            ),
        )
        setContentView(root)
    }

    override fun onDestroy() {
        val view = shown
        shown = null
        if (KiraWatch.activity === this) KiraWatch.activity = null
        if (view != null) {
            (view.parent as? ViewGroup)?.removeView(view)
            view.setOnTouchListener(null)
            // Si torna nascosta: le immagini tornano spente, come le lascia la
            // sessione quando nessuno guarda.
            view.settings.loadsImagesAutomatically = false
            view.visibility = View.GONE
        }
        super.onDestroy()
    }
}
