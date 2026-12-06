package com.flagdizero.jenny

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.Context
import android.content.Intent
import android.graphics.Path
import android.graphics.Rect
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * Il ripiego Chrome: guidare il Chrome vero dell'utente, quello con i suoi
 * accessi già fatti, quando la WebView interna non basta (Google non la lascia
 * entrare, e una pagina che chiede l'account vive lì).
 *
 * Tre regole, e sono la ragione per cui questo servizio esiste separato da
 * `HandsService`:
 *
 * 1. **Solo Chrome.** `res/xml/kira_chrome_service.xml` limita i pacchetti:
 *    il servizio non vede e non tocca nessun'altra app.
 * 2. **Solo la scheda che ha aperto lui.** `ownTab` si alza con `open()` e
 *    nient'altro: nessuna azione tocca una scheda aperta dall'utente.
 * 3. **Nessun campo sensibile.** Password, codici e carte sono nascosti nella
 *    lettura e rifiutati nella scrittura: li riempie l'utente.
 *
 * Funziona da Android 8 in su, che è il motivo per cui sta qui: le mani di
 * Jenny (`HandsService`) vogliono Android 14, e il telefono di casa è un
 * Android 10.
 */
class KiraChromeService : AccessibilityService() {

    private val engine = KiraChromeEngine()

    /** Vero solo dopo un `open()` di questo task: le altre schede non si toccano. */
    @Volatile private var ownTab = false

    override fun onServiceConnected() { instance = this }

    override fun onUnbind(intent: Intent?): Boolean {
        if (instance === this) instance = null
        return super.onUnbind(intent)
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {}

    override fun onInterrupt() {}

    fun resetTask() { ownTab = false }

    private fun chromeRoot(): AccessibilityNodeInfo? =
        rootInActiveWindow?.takeIf { n ->
            val p = n.packageName?.toString().orEmpty()
            p.startsWith("com.android.chrome") || p.startsWith("com.chrome.")
        }

    fun snapshot(): String {
        guard()?.let { return it }
        val root = chromeRoot() ?: return NOT_IN_FRONT
        return engine.snapshot(root)
    }

    fun readText(cap: Int): String {
        guard()?.let { return it }
        val root = chromeRoot() ?: return NOT_IN_FRONT
        val text = engine.pageText(root, cap)
        return if (text.isBlank()) "The page shows no readable text right now." else text
    }

    fun click(ref: Int): String {
        guard()?.let { return it }
        val err = engine.click(ref)
        if (err == null) { settle(); return "Clicked [$ref].\n" + snapshot() }
        if (err == "needs-gesture") {
            val b = engine.bounds(ref) ?: return "Unknown ref $ref. Take a new snapshot."
            if (tap(b)) { settle(); return "Clicked [$ref] with a gesture.\n" + snapshot() }
            return "Could not click [$ref]."
        }
        return err
    }

    fun type(ref: Int, text: String): String {
        guard()?.let { return it }
        val err = engine.setText(ref, text) ?: run { settle(); return "Typed into [$ref].\n" + snapshot() }
        return err
    }

    fun enter(ref: Int): String {
        guard()?.let { return it }
        val err = engine.pressEnter(if (ref > 0) ref else null) ?: run { settle(); return "Pressed Enter.\n" + snapshot() }
        return err
    }

    fun back(): String {
        guard()?.let { return it }
        performGlobalAction(GLOBAL_ACTION_BACK)
        settle()
        return "Went back.\n" + snapshot()
    }

    fun scroll(forward: Boolean): String {
        guard()?.let { return it }
        val root = chromeRoot()
        if (engine.scroll(root, forward) != null) {
            val dm = resources.displayMetrics
            val x = dm.widthPixels / 2
            val h = dm.heightPixels
            swipe(x, if (forward) (h * 0.7).toInt() else (h * 0.3).toInt(), x, if (forward) (h * 0.3).toInt() else (h * 0.7).toInt())
        }
        settle()
        return "Scrolled ${if (forward) "down" else "up"}.\n" + snapshot()
    }

    /** Apre l'indirizzo in una scheda NUOVA di Chrome. */
    fun open(url: String): String {
        val safe = normalize(url) ?: return "Refused: only http and https links."
        return try {
            startActivity(
                Intent(Intent.ACTION_VIEW, Uri.parse(safe))
                    .setPackage("com.android.chrome")
                    .putExtra("com.android.browser.application_id", "com.flagdizero.jenny.chrome." + System.currentTimeMillis())
                    .putExtra("create_new_tab", true)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
            ownTab = true
            Thread.sleep(2500)
            "Opened in Chrome: $safe\n" + snapshot()
        } catch (e: Exception) {
            "Could not open Chrome (${e.javaClass.simpleName}). Is Chrome installed?"
        }
    }

    fun returnToApp(): String {
        val i = packageManager.getLaunchIntentForPackage(packageName) ?: return "Could not come back."
        startActivity(i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT))
        return "Back in the app."
    }

    private fun guard(): String? = when {
        !ownTab -> NO_TAB
        chromeRoot() == null -> NOT_IN_FRONT
        else -> null
    }

    private fun settle() { Thread.sleep(900) }

    private fun tap(b: Rect): Boolean = swipe(b.centerX(), b.centerY(), b.centerX(), b.centerY(), 60)

    private fun swipe(x1: Int, y1: Int, x2: Int, y2: Int, ms: Long = 350): Boolean {
        val p = Path().apply { moveTo(x1.toFloat(), y1.toFloat()); lineTo(x2.toFloat(), y2.toFloat()) }
        val done = CountDownLatch(1)
        var ok = false
        val cb = object : GestureResultCallback() {
            override fun onCompleted(g: GestureDescription?) { ok = true; done.countDown() }
            override fun onCancelled(g: GestureDescription?) { done.countDown() }
        }
        if (!dispatchGesture(GestureDescription.Builder().addStroke(GestureDescription.StrokeDescription(p, 0, ms)).build(), cb, null)) return false
        done.await(3, TimeUnit.SECONDS)
        return ok
    }

    private fun normalize(url: String): String? {
        val t = url.trim()
        if (t.isEmpty()) return null
        val withScheme = if (t.startsWith("http://") || t.startsWith("https://")) t else "https://$t"
        return if (withScheme.startsWith("http://") || withScheme.startsWith("https://")) withScheme else null
    }

    companion object {
        @Volatile var instance: KiraChromeService? = null

        private const val NO_TAB =
            "Refused: open the page first with chrome_open. I only work in the tab I opened myself, never in the user's tabs."
        private const val NOT_IN_FRONT =
            "Chrome is not in front. Use chrome_open to open the page, then read it."
    }
}

/** Un nodo come lo vede il modello: niente oggetti Android, così la formattazione è leggibile e stabile. */
private data class KiraNode(
    val cls: String, val text: String, val desc: String, val hint: String, val viewId: String,
    val clickable: Boolean, val editable: Boolean, val scrollable: Boolean, val checked: Boolean?,
    val password: Boolean, val bounds: Rect, val sized: Boolean
)

/** Il motore: legge l'albero di Chrome, numera ciò che si può toccare, agisce sui numeri. */
private class KiraChromeEngine {
    private var nodes: List<AccessibilityNodeInfo> = emptyList()
    private var lite: List<KiraNode> = emptyList()
    private var interactive: List<Int> = emptyList()

    fun snapshot(root: AccessibilityNodeInfo): String {
        val all = mutableListOf<AccessibilityNodeInfo>()
        collect(root, all, 0)
        val infos = all.map { toNode(it) }
        val keep = infos.withIndex().filter { (_, n) -> n.sized && (n.clickable || n.editable || n.scrollable || label(n).isNotEmpty()) }.take(150)
        nodes = keep.map { all[it.index] }
        lite = keep.map { it.value }
        interactive = lite.withIndex().filter { it.value.clickable || it.value.editable || it.value.scrollable }.map { it.index }
        val urlBar = infos.firstOrNull { it.viewId.endsWith("url_bar") }?.text.orEmpty()
        val sb = StringBuilder()
        sb.append("Chrome page (read through accessibility). URL bar: ").append(urlBar.take(200)).append('\n')
        sb.append("Elements (the number is the ref):\n")
        var ref = 1
        for (n in lite) {
            val actable = n.clickable || n.editable || n.scrollable
            if (actable) sb.append('[').append(ref++).append("] ") else sb.append("    ")
            sb.append(role(n))
            val lbl = label(n)
            if (sensitive(n)) {
                if (lbl.isNotEmpty() && !n.password) sb.append(" \"").append(lbl.take(30)).append('"')
                sb.append(" (hidden: sensitive field, the user must fill it)")
            } else if (lbl.isNotEmpty()) sb.append(" \"").append(lbl).append('"')
            if (n.checked != null) sb.append(if (n.checked) " [checked]" else " [unchecked]")
            sb.append('\n')
        }
        if (lite.isEmpty()) sb.append("(nothing readable on this page yet: it may still be loading)\n")
        return sb.toString()
    }

    fun pageText(root: AccessibilityNodeInfo, cap: Int): String {
        val sb = StringBuilder()
        walkText(root, sb, 0, cap)
        return sb.toString()
    }

    fun bounds(ref: Int): Rect? = liteOf(ref)?.bounds

    fun click(ref: Int): String? {
        val n = node(ref) ?: return "Unknown ref $ref (refs belong to the last snapshot). Take a new snapshot."
        n.refresh()
        var cur: AccessibilityNodeInfo? = n
        var hops = 0
        while (cur != null && hops < 6) {
            if (cur.isClickable && cur.performAction(AccessibilityNodeInfo.ACTION_CLICK)) return null
            cur = cur.parent
            hops++
        }
        return "needs-gesture"
    }

    fun setText(ref: Int, text: String): String? {
        val n = node(ref) ?: return "Unknown ref $ref. Take a new snapshot."
        val l = liteOf(ref) ?: return "Unknown ref $ref. Take a new snapshot."
        if (sensitive(l)) return "Refused: that is a password, code or card field. Ask the user to type it."
        if (!l.editable) return "Element $ref is not a text field."
        n.performAction(AccessibilityNodeInfo.ACTION_FOCUS)
        val args = Bundle().apply { putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text) }
        return if (n.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)) null else "The field refused the text."
    }

    fun scroll(root: AccessibilityNodeInfo?, forward: Boolean): String? {
        val target = nodes.firstOrNull { it.isScrollable } ?: root?.let { findScrollable(it) } ?: return "needs-gesture"
        val action = if (forward) AccessibilityNodeInfo.ACTION_SCROLL_FORWARD else AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
        return if (target.performAction(action)) null else "needs-gesture"
    }

    fun pressEnter(ref: Int?): String? {
        val n = (ref?.let { node(it) }) ?: nodes.firstOrNull { it.isFocused } ?: return "No focused field."
        return if (Build.VERSION.SDK_INT >= 30 && n.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id)) null
        else "Enter is not available through accessibility on this Android version. Click the page's search or submit button instead."
    }

    private fun findScrollable(n: AccessibilityNodeInfo): AccessibilityNodeInfo? {
        if (n.isScrollable) return n
        for (i in 0 until n.childCount) n.getChild(i)?.let { c -> findScrollable(c)?.let { return it } }
        return null
    }

    private fun collect(n: AccessibilityNodeInfo, out: MutableList<AccessibilityNodeInfo>, depth: Int) {
        if (out.size > 600 || depth > 60) return
        if (n.isVisibleToUser) out.add(n)
        for (i in 0 until n.childCount) n.getChild(i)?.let { collect(it, out, depth + 1) }
    }

    private fun walkText(n: AccessibilityNodeInfo, sb: StringBuilder, depth: Int, cap: Int) {
        if (sb.length >= cap || depth > 80) return
        if (n.isVisibleToUser && !sensitive(toNode(n))) {
            val t = (n.text?.toString().orEmpty().ifBlank { n.contentDescription?.toString().orEmpty() }).trim()
            if (t.isNotEmpty()) {
                if (sb.isNotEmpty() && !sb.endsWith("\n")) sb.append('\n')
                sb.append(t)
            }
        }
        for (i in 0 until n.childCount) n.getChild(i)?.let { walkText(it, sb, depth + 1, cap) }
    }

    private fun toNode(n: AccessibilityNodeInfo): KiraNode {
        val r = Rect()
        n.getBoundsInScreen(r)
        return KiraNode(
            n.className?.toString().orEmpty(), n.text?.toString().orEmpty(), n.contentDescription?.toString().orEmpty(),
            if (Build.VERSION.SDK_INT >= 26) n.hintText?.toString().orEmpty() else "", n.viewIdResourceName.orEmpty(),
            n.isClickable, n.isEditable, n.isScrollable, if (n.isCheckable) n.isChecked else null, n.isPassword,
            r, r.width() > 1 && r.height() > 1
        )
    }

    private fun node(ref: Int): AccessibilityNodeInfo? = interactive.getOrNull(ref - 1)?.let { nodes.getOrNull(it) }

    private fun liteOf(ref: Int): KiraNode? = interactive.getOrNull(ref - 1)?.let { lite.getOrNull(it) }

    private fun role(n: KiraNode): String = when {
        n.password -> "password"
        n.editable -> "textbox"
        n.cls.endsWith("Button") -> "button"
        n.cls.endsWith("CheckBox") -> "checkbox"
        n.cls.endsWith("RadioButton") -> "radio"
        n.cls.endsWith("Switch") -> "switch"
        n.cls.endsWith("Spinner") -> "select"
        n.cls.endsWith("EditText") -> "textbox"
        n.cls.endsWith("Image") || n.cls.endsWith("ImageView") -> "image"
        n.clickable -> "clickable"
        n.scrollable -> "scrollable"
        else -> "text"
    }

    private fun label(n: KiraNode): String =
        (n.text.ifBlank { n.desc }.ifBlank { n.hint }).replace(Regex("\\s+"), " ").trim().take(80)

    private fun sensitive(n: KiraNode): Boolean =
        n.password || SENSITIVE.containsMatchIn(n.hint) || SENSITIVE.containsMatchIn(n.desc) ||
            (n.editable && SENSITIVE.containsMatchIn(n.viewId))

    companion object {
        private val SENSITIVE = Regex(
            "password|passcode|otp|one.?time|verification code|security code|card number|cvv|cvc|ssn|" +
                "كلمة|رمز|كود|بطاقة",
            RegexOption.IGNORE_CASE
        )
    }
}

/**
 * Il ponte verso Python (`jenny/runtime/chrome.py`). Un'istanza per processo, costruita
 * da Chaquopy con il Context dell'applicazione; i metodi girano sul thread del chiamante
 * e parlano con il servizio, che vive nel processo.
 */
class KiraChromeBridge(private val lastContext: Context) {

    private fun svc(): KiraChromeService? = KiraChromeService.instance

    fun state(): String = if (svc() != null) "on" else "off"

    fun open(url: String): String = svc()?.open(url) ?: OFF
    fun snapshot(): String = svc()?.snapshot() ?: OFF
    fun readPage(maxChars: Int): String = svc()?.readText(maxChars.coerceIn(1000, 200000)) ?: OFF
    fun click(ref: Int): String = svc()?.click(ref) ?: OFF
    fun type(ref: Int, text: String): String = svc()?.type(ref, text) ?: OFF
    fun enter(ref: Int): String = svc()?.enter(ref) ?: OFF
    fun scroll(forward: Boolean): String = svc()?.scroll(forward) ?: OFF
    fun back(): String = svc()?.back() ?: OFF
    fun returnToApp(): String = svc()?.returnToApp() ?: OFF

    /** Apre le impostazioni di Accessibilità di Android, dove l'utente accende il servizio. */
    fun openSettings(): String {
        val i = Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        return try {
            lastContext.startActivity(i)
            "Opened Android's Accessibility settings. Turn on \"$SERVICE_LABEL\"."
        } catch (e: Exception) {
            "Could not open the settings (${e.javaClass.simpleName}). Android Settings > Accessibility > $SERVICE_LABEL."
        }
    }

    companion object {
        const val SERVICE_LABEL = "Kira — Chrome"
        private const val OFF =
            "Chrome mode is off: the user has to turn on \"Kira — Chrome\" in Android Settings > Accessibility. " +
                "Call chrome_setup to open that screen for them, or use the browser_* tools instead."
    }
}
