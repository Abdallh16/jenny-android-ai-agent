"""Il browser controllato dal protocollo DevTools (``agent.browser_cdp``).

Perche' esiste: ogni passo del motore JS costava un giro sul main thread, il
trasporto di 42 KB di script e un'attesa fissa. L'08/12/2026 l'utente ha
misurato venticinque secondi e piu' di dieci passi per un pulsante, e ha chiesto
di smettere di provare a caso. Il trasporto sta in Kotlin (``BrowserCdp``); qui
c'e' il mestiere: leggere la pagina in **un** comando, toccare con un tocco vero,
e aspettare una condizione invece di dormire.

Tre regole, e sono tutte sue:

1. **Si legge in un giro.** Un ``Runtime.evaluate`` che torna l'elenco degli
   elementi con la loro scatola: niente script da 42 KB, niente dieci chiamate.
2. **Si tocca quello che c'e' in quel punto.** Prima di ogni tocco si chiede
   ``document.elementFromPoint``: se sopra c'e' un altro elemento, si dice cos'e'
   e si prova a toglierlo (un tocco sul velo, o Esc), invece di ritentare il
   click che non arriva.
3. **La fotografia e' un albero con gli uid.** Ogni elemento porta il suo
   ``uid`` (``1_7``), che e' suo e non la sua posizione: e' quello che i passi
   ricevono, come nello snapshot di ``chrome-devtools-mcp``.
4. **Si aspetta una condizione.** ``awaitPromise`` su una promessa che si chiude
   quando la pagina cambia, con un tetto: una chiamata, non un ciclo di attese.

Il tocco passa da ``Input.dispatchTouchEvent``, cioe' dalla pipeline di input del
renderer: e' un evento fidato, non un ``el.click()`` che i controlli di Google
ignorano.
"""

from __future__ import annotations

import json
import time
from typing import Any, Awaitable, Callable
from urllib.parse import urlsplit

# Un elemento che vale la pena mostrare o toccare. La stessa lista del motore JS,
# cosi' il modello vede le stesse cose da tutte e due le strade.
_TAPPABLE = (
    "a,button,input,textarea,select,summary,label,"
    "[role=button],[role=link],[role=menuitem],[role=option],[role=tab],"
    "[role=checkbox],[role=radio],[role=switch],[role=combobox],[role=textbox],"
    "[contenteditable=''],[contenteditable='true'],[onclick],[tabindex]"
)

# La struttura, non solo i comandi: senza intestazioni e regioni la fotografia
# e' un elenco piatto, e chi la legge non sa cosa sta dentro cosa. E' la forma
# dello snapshot di ``chrome-devtools-mcp``: un albero, non una lista.
_STRUCTURE = "h1,h2,h3,h4,h5,h6,[role=heading],main,nav,form,article,section,dialog"

_SNAPSHOT_JS = """
(() => {
  const max = %d;
  const list = [];
  // L'uid di un elemento e' suo, non la sua posizione nella lista: due
  // fotografie di seguito non cambiano i numeri sotto il modello, e un uid
  // vecchio resta riconoscibile invece di puntare a un altro elemento.
  const uids = (window.__kiraUids = window.__kiraUids || new WeakMap());
  let counter = (window.__kiraUidCounter = window.__kiraUidCounter || 0);
  const uidOf = (el) => {
    let id = uids.get(el);
    if (!id) {
      counter += 1;
      window.__kiraUidCounter = counter;
      id = '1_' + counter;
      uids.set(el, id);
    }
    return id;
  };
  const vis = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return false;
    const s = getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0';
  };
  const roleOf = (el) => {
    const explicit = el.getAttribute && el.getAttribute('role');
    if (explicit) return explicit;
    const tag = el.tagName.toLowerCase();
    if (/^h[1-6]$/.test(tag)) return 'heading';
    if (tag === 'main' || tag === 'nav' || tag === 'form' || tag === 'article' ||
        tag === 'section' || tag === 'dialog') return 'region';
    if (tag === 'a') return 'link';
    if (tag === 'button') return 'button';
    if (tag === 'select') return 'combobox';
    if (tag === 'textarea') return 'textbox';
    if (tag === 'input') {
      const t = (el.type || 'text').toLowerCase();
      if (t === 'checkbox') return 'checkbox';
      if (t === 'radio') return 'radio';
      if (t === 'submit' || t === 'button') return 'button';
      return 'textbox';
    }
    return tag;
  };
  const nameOf = (el) => {
    const raw = el.getAttribute('aria-label') || el.getAttribute('placeholder') ||
      el.getAttribute('title') || el.innerText || el.value || '';
    return String(raw).replace(/\\s+/g, ' ').trim().slice(0, 70);
  };
  const pathOf = (el) => {
    if (el.id) return '#' + CSS.escape(el.id);
    const bits = [];
    let node = el;
    while (node && node.nodeType === 1 && bits.length < 5) {
      let part = node.tagName.toLowerCase();
      const parent = node.parentElement;
      if (parent) {
        const same = Array.from(parent.children).filter((c) => c.tagName === node.tagName);
        if (same.length > 1) part += ':nth-of-type(' + (same.indexOf(node) + 1) + ')';
      }
      bits.unshift(part);
      node = node.parentElement;
    }
    return bits.join(' > ');
  };
  const found = [];
  const seen = new Set();
  for (const el of document.querySelectorAll(%s)) {
    if (seen.has(el) || !vis(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.bottom < 0 || r.top > (window.innerHeight || 800)) continue;
    seen.add(el);
    found.push(el);
    if (found.length >= 200) break;
  }
  const inside = new Set(found);
  for (const el of found) {
    const r = el.getBoundingClientRect();
    let depth = 0;
    let parent = el.parentElement;
    while (parent) {
      if (inside.has(parent)) depth += 1;
      parent = parent.parentElement;
    }
    list.push({
      uid: uidOf(el),
      depth: Math.min(depth, 12),
      role: roleOf(el),
      name: nameOf(el),
      sel: pathOf(el),
      box: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
      disabled: !!(el.disabled || el.getAttribute('aria-disabled') === 'true'),
    });
  }
  const text = (document.body ? document.body.innerText : '') || '';
  return JSON.stringify({
    url: location.href,
    title: document.title,
    elements: list,
    text: text.replace(/\\n{3,}/g, '\\n\\n').slice(0, max),
  });
})()
"""


# L'interfaccia di Kira gira su una WebView locale dello stesso processo: e' un
# target dei devtools come la pagina del browser, ed e' quello che il 09/12
# veniva scelto al posto della pagina.
def _is_own_ui(url: str) -> bool:
    low = url.lower()
    return (
        low.startswith("http://127.0.0.1:")
        or low.startswith("http://localhost:")
        or low.startswith("file://")
        or low.startswith("chrome://")
        or low.startswith("about:")
        or not low
    )


def _norm(url: str) -> str:
    return url.split("#", 1)[0].strip()


def choose_target(targets: Any, expected_url: str = "") -> tuple[dict[str, Any] | None, str]:
    """Quale target dei devtools seguire: **la pagina che il browser mostra**.

    Il primo della lista non va bene: nello stesso processo vivono anche
    l'interfaccia di Kira (``127.0.0.1:18790``) e ogni altra WebView dell'app.
    Si cerca l'indirizzo che il browser sta mostrando; se non c'e' si scarta
    l'interfaccia di Kira e si accetta solo una scelta senza ambiguita'. Nel
    dubbio non si sceglie: meglio dirlo che toccare la pagina sbagliata.
    """
    pages = [
        t for t in (targets or [])
        if isinstance(t, dict) and str(t.get("webSocketDebuggerUrl") or "").strip()
    ]
    if not pages:
        return None, "the devtools socket lists no page at all"
    want = _norm(str(expected_url or ""))
    if want and want not in ("about:blank",):
        for target in pages:
            if _norm(str(target.get("url") or "")) == want:
                return target, ""
        w = urlsplit(want)
        for target in pages:
            u = urlsplit(_norm(str(target.get("url") or "")))
            if w.netloc and u.netloc == w.netloc and u.path == w.path:
                return target, ""
        # Un indirizzo atteso c'e' e nessun target lo mostra: non si sceglie un
        # altro. Agganciarsi alla pagina sbagliata fa leggere e toccare cose che
        # l'utente non sta guardando.
        listed = ", ".join(str(t.get("url") or "?") for t in pages[:4])
        return None, (
            f"none of the {len(pages)} targets is the page the browser is showing "
            f"(browser: {want}; targets: {listed})"
        )
    others = [t for t in pages if not _is_own_ui(str(t.get("url") or ""))]
    if len(others) == 1:
        return others[0], ""
    if len(pages) == 1:
        return pages[0], ""
    listed = ", ".join(str(t.get("url") or "?") for t in pages[:4])
    return None, (
        f"none of the {len(pages)} targets is the page the browser is showing "
        f"(browser: {want or 'nothing'}; targets: {listed})"
    )


def _js_string(value: str) -> str:
    """Una stringa dentro il JS, senza sorprese di quoting."""
    return json.dumps(value)


class CdpEngine:
    """Le tre mosse del mestiere, sopra un ``call`` che parla CDP.

    ``call`` e' una coroutine ``(method, params, timeout) -> dict``: cosi' questo
    file si prova senza telefono, con un finto che risponde.
    """

    def __init__(self, call: Callable[[str, dict[str, Any], float], Awaitable[dict[str, Any]]],
                 batch: Callable[[list[dict[str, Any]], float], Awaitable[list[dict[str, Any]]]],
                 timeout: float = 20.0) -> None:
        self._call = call
        self._batch = batch
        self._timeout = timeout
        self.timings: list[tuple[str, float]] = []

    # ---------------------------------------------------------------- lettura

    async def snapshot(self, max_chars: int = 2000) -> dict[str, Any]:
        """La pagina in un comando: indirizzo, titolo, elementi con la scatola."""
        started = time.monotonic()
        js = _SNAPSHOT_JS % (max_chars, _js_string(_TAPPABLE + "," + _STRUCTURE))
        out = await self._call(
            "Runtime.evaluate",
            {"expression": js, "returnByValue": True, "awaitPromise": True},
            self._timeout,
        )
        self.timings.append(("snapshot", (time.monotonic() - started) * 1000))
        if out.get("error"):
            return {"error": str(out["error"])}
        value = (out.get("result") or {}).get("value")
        if not isinstance(value, str):
            return {"error": "the page returned no snapshot"}
        try:
            return json.loads(value)
        except ValueError:
            return {"error": "the page returned a snapshot I could not read"}

    async def wait_ready(self, timeout_s: float = 8.0) -> bool:
        """Aspetta che il frame abbia finito di caricare, invece di dormire.

        Il 12/12 la prima lettura e' arrivata su ``about:blank`` mentre la
        pagina stava ancora caricando: la fotografia era vuota e ogni passo dopo
        cadeva con lei. Qui si chiede ``document.readyState`` finche' non dice
        ``complete``, con un tetto: una chiamata corta, non un'attesa fissa.
        """
        deadline = time.monotonic() + max(0.0, timeout_s)
        while True:
            out = await self._call(
                "Runtime.evaluate",
                {"expression": "document.readyState", "returnByValue": True},
                4.0,
            )
            state = str(((out.get("result") or {}).get("value")) or "")
            if state == "complete":
                return True
            if time.monotonic() >= deadline:
                return False
            await self._quiet(0.25)

    async def hit_test(self, x: int, y: int) -> dict[str, Any]:
        """Chi c'e' davvero in quel punto, adesso."""
        js = (
            "(() => { const e = document.elementFromPoint(%d, %d);"
            " if (!e) return JSON.stringify({none: true});"
            " const r = e.getBoundingClientRect();"
            " return JSON.stringify({tag: e.tagName.toLowerCase(),"
            " role: e.getAttribute('role') || '',"
            " name: String(e.getAttribute('aria-label') || e.innerText || e.value || '')"
            ".replace(/\\s+/g, ' ').trim().slice(0, 60),"
            " box: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)] }); })()"
        ) % (int(x), int(y))
        out = await self._call(
            "Runtime.evaluate",
            {"expression": js, "returnByValue": True, "awaitPromise": True},
            self._timeout,
        )
        if out.get("error"):
            return {"error": str(out["error"])}
        value = (out.get("result") or {}).get("value")
        try:
            return json.loads(value) if isinstance(value, str) else {"error": "no answer"}
        except ValueError:
            return {"error": "unreadable hit test"}

    # ------------------------------------------------------------------ tocco

    async def tap(self, x: int, y: int) -> str:
        """Un tocco **vero** nel punto: touchStart e touchEnd, una sola andata."""
        calls = [
            {"method": "Input.dispatchTouchEvent", "params": {
                "type": "touchStart",
                "touchPoints": [{"x": int(x), "y": int(y), "radiusX": 6, "radiusY": 6, "force": 1}],
            }},
            {"method": "Input.dispatchTouchEvent", "params": {"type": "touchEnd", "touchPoints": []}},
        ]
        started = time.monotonic()
        answers = await self._batch(calls, self._timeout)
        self.timings.append(("tap", (time.monotonic() - started) * 1000))
        for answer in answers:
            if isinstance(answer, dict) and answer.get("error"):
                return str(answer["error"])
        return ""

    async def key(self, name: str, code: int) -> str:
        """Un tasto vero: serve a chiudere un velo senza sapere dov'e' la X."""
        calls = [
            {"method": "Input.dispatchKeyEvent", "params": {
                "type": "rawKeyDown", "key": name, "windowsVirtualKeyCode": code,
            }},
            {"method": "Input.dispatchKeyEvent", "params": {
                "type": "keyUp", "key": name, "windowsVirtualKeyCode": code,
            }},
        ]
        answers = await self._batch(calls, self._timeout)
        for answer in answers:
            if isinstance(answer, dict) and answer.get("error"):
                return str(answer["error"])
        return ""

    # ------------------------------------------------------------------ attesa

    async def wait_until(self, condition: str, timeout_s: float = 4.0) -> bool:
        """Aspetta **una condizione** dentro la pagina, non un ``sleep``.

        La promessa si chiude appena la condizione e' vera (un MutationObserver
        sulla pagina), e il tetto e' il tempo massimo che siamo disposti a
        perdere: una chiamata sola, non un ciclo di attese dal lato Python.
        """
        js = (
            "new Promise((resolve) => {"
            "  const done = () => resolve(true);"
            "  try { if ((%s)) return done(); } catch (e) {}"
            "  let settled = false;"
            "  const finish = () => { if (settled) return; settled = true; try { obs.disconnect(); } catch (e) {} done(); };"
            "  const obs = new MutationObserver(() => { try { if ((%s)) finish(); } catch (e) {} });"
            "  try { obs.observe(document.documentElement, {childList: true, subtree: true, attributes: true}); } catch (e) {}"
            "  setTimeout(finish, %d);"
            "})"
        ) % (condition, condition, int(timeout_s * 1000))
        started = time.monotonic()
        out = await self._call(
            "Runtime.evaluate",
            {"expression": js, "returnByValue": True, "awaitPromise": True},
            self._timeout + timeout_s,
        )
        self.timings.append(("wait", (time.monotonic() - started) * 1000))
        if out.get("error"):
            return False
        return bool((out.get("result") or {}).get("value"))

    async def settle(self, timeout_s: float = 3.0) -> bool:
        """La pagina si e' posata: niente piu' mutazioni per un attimo."""
        return await self._quiet(timeout_s)

    async def _quiet(self, timeout_s: float) -> bool:
        """``document.readyState`` completo e nessuna mutazione da 150 ms."""
        js = (
            "new Promise((resolve) => {"
            "  let quiet = 0, settled = false;"
            "  const finish = () => { if (!settled) { settled = true; try { obs.disconnect(); } catch (e) {} resolve(true); } };"
            "  const obs = new MutationObserver(() => { quiet = 0; });"
            "  try { obs.observe(document.documentElement, {childList: true, subtree: true, attributes: true}); } catch (e) { return resolve(true); }"
            "  const tick = setInterval(() => { quiet += 50; if (quiet >= 150) { clearInterval(tick); finish(); } }, 50);"
            "  setTimeout(() => { clearInterval(tick); finish(); }, %d);"
            "})"
        ) % int(timeout_s * 1000)
        started = time.monotonic()
        out = await self._call(
            "Runtime.evaluate",
            {"expression": js, "returnByValue": True, "awaitPromise": True},
            self._timeout + timeout_s,
        )
        self.timings.append(("settle", (time.monotonic() - started) * 1000))
        return not out.get("error")

    # ------------------------------------------------------------------ azione

    async def click(self, element: dict[str, Any]) -> dict[str, Any]:
        """Tocca l'elemento **dopo** aver guardato cosa c'e' in quel punto.

        Se sopra c'e' un altro elemento si dice cos'e', e si prova a toglierlo:
        un tocco sul velo lo chiude, e poi si guarda di nuovo. Solo allora si
        tocca il bersaglio. Mai due volte la stessa cosa senza dirlo.
        """
        box = element.get("box") or [0, 0, 0, 0]
        if len(box) != 4 or box[2] <= 0 or box[3] <= 0:
            return {"ok": False, "error": "that element has no box on screen"}
        x = int(box[0] + box[2] / 2)
        y = int(box[1] + box[3] / 2)
        hit = await self.hit_test(x, y)
        if hit.get("error"):
            return {"ok": False, "error": str(hit["error"])}
        if hit.get("none"):
            return {"ok": False, "error": f"nothing is at ({x},{y}) any more"}
        # «Lo stesso elemento» e' ruolo **e** nome, oppure ruolo e scatola. La
        # sola scatola non basta: un velo sta esattamente sopra il pulsante, con
        # la stessa scatola, ed e' proprio il caso che qui si deve distinguere.
        same = (
            str(hit.get("name") or "")[:40] == str(element.get("name") or "")[:40]
            and str(hit.get("role") or "") == str(element.get("role") or "")
        ) or (
            hit.get("box") == element.get("box")
            and str(hit.get("role") or "") == str(element.get("role") or "")
        )
        if not same:
            # Il velo: si tocca lui (un backdrop si chiude cosi'), poi si guarda.
            await self.tap(x, y)
            await self._quiet(1.5)
            again = await self.hit_test(x, y)
            if again.get("error") or again.get("none"):
                return {"ok": False, "error": "what was covering it went away and so did it"}
            still = not (
                (
                    str(again.get("name") or "")[:40] == str(element.get("name") or "")[:40]
                    and str(again.get("role") or "") == str(element.get("role") or "")
                )
                or (
                    again.get("box") == element.get("box")
                    and str(again.get("role") or "") == str(element.get("role") or "")
                )
            )
            if still:
                cover = f"{again.get('role') or again.get('tag')} \"{again.get('name') or ''}\""
                await self.key("Escape", 27)
                await self._quiet(1.0)
                return {
                    "ok": False,
                    "error": (
                        f"something else is on top of it ({cover}), and closing it did not "
                        "bring the element back. Take a fresh snapshot: it moved or the "
                        "overlay wants a choice first."
                    ),
                }
            tapped_cover = f"{hit.get('role') or hit.get('tag')} \"{hit.get('name') or ''}\""
        else:
            tapped_cover = ""
        err = await self.tap(x, y)
        if err:
            return {"ok": False, "error": err}
        return {"ok": True, "x": x, "y": y, "closed": tapped_cover}

    async def type_text(self, element: dict[str, Any], text: str) -> dict[str, Any]:
        """Prima il fuoco (un tocco vero), poi il testo (``Input.insertText``)."""
        box = element.get("box") or [0, 0, 0, 0]
        if len(box) != 4 or box[2] <= 0 or box[3] <= 0:
            return {"ok": False, "error": "that field has no box on screen"}
        focused = await self.click(element)
        if not focused.get("ok"):
            return focused
        err = ""
        answers = await self._batch(
            [{"method": "Input.insertText", "params": {"text": text}}], self._timeout,
        )
        for answer in answers:
            if isinstance(answer, dict) and answer.get("error"):
                err = str(answer["error"])
        if err:
            return {"ok": False, "error": err}
        return {"ok": True}

    # ---------------------------------------------------- gli altri passi

    async def select(self, element: dict[str, Any], value: str) -> dict[str, Any]:
        """Sceglie una voce di un ``<select>`` vero. Gli altri li tocca chi chiama."""
        sel = str(element.get("sel") or "")
        if not sel:
            return {"ok": False, "error": "that dropdown has no selector on this page"}
        js = (
            "(() => { const el = document.querySelector(%s);"
            " if (!el) return JSON.stringify({error: 'it is no longer on the page'});"
            " if (el.tagName.toLowerCase() !== 'select') return JSON.stringify({"
            " error: 'not a dropdown: ' + el.tagName.toLowerCase() + '. For a custom listbox, "
            "click it and then click the option in the next snapshot.' });"
            " const want = %s.toLowerCase(); let picked = -1;"
            " for (let i = 0; i < el.options.length; i++) { const o = el.options[i];"
            " if (String(o.value).toLowerCase() === want ||"
            " String(o.text).replace(/\\s+/g, ' ').trim().toLowerCase() === want) { picked = i; break; } }"
            " if (picked < 0) return JSON.stringify({error: 'no option ' + JSON.stringify(%s) + ' in this list'});"
            " el.selectedIndex = picked;"
            " el.dispatchEvent(new Event('input', {bubbles: true}));"
            " el.dispatchEvent(new Event('change', {bubbles: true}));"
            " return JSON.stringify({ok: true, selected: String(el.options[picked].text)}); })()"
        ) % (json.dumps(sel), json.dumps(value), json.dumps(value))
        out = await self._call(
            "Runtime.evaluate",
            {"expression": js, "returnByValue": True, "awaitPromise": True},
            self._timeout,
        )
        return self._answer(out)

    async def press(self, key: str, code: int) -> dict[str, Any]:
        """Un tasto vero, per la pipeline di input: non un evento costruito a mano."""
        answers = await self._batch(
            [
                {"method": "Input.dispatchKeyEvent", "params": {
                    "type": "rawKeyDown", "key": key, "windowsVirtualKeyCode": int(code),
                }},
                {"method": "Input.dispatchKeyEvent", "params": {
                    "type": "keyUp", "key": key, "windowsVirtualKeyCode": int(code),
                }},
            ],
            self._timeout,
        )
        for answer in answers:
            if isinstance(answer, dict) and answer.get("error"):
                return {"ok": False, "error": str(answer["error"])}
        return {"ok": True}

    async def scroll(self, screens: float, direction: str = "down") -> dict[str, Any]:
        """Scorre di schermate intere, come farebbe un dito sulla pagina."""
        amount = screens * 0.85
        if direction == "up":
            amount = -amount
        js = (
            "(() => { window.scrollBy(0, window.innerHeight * %s);"
            " return JSON.stringify({ok: true, scrollY: Math.round(window.scrollY)}); })()"
        ) % (json.dumps(round(amount, 3)))
        out = await self._call(
            "Runtime.evaluate",
            {"expression": js, "returnByValue": True, "awaitPromise": True},
            self._timeout,
        )
        return self._answer(out)

    async def read_text(
        self, element: dict[str, Any] | None, max_chars: int = 4000,
    ) -> dict[str, Any]:
        """La prosa di una regione (o di tutta la pagina), senza toccare niente.

        Il ref lo risolve chi chiama: qui arriva l'elemento dello snapshot, con
        il suo selettore e la sua scatola.
        """
        if element is None:
            target = "document.body"
        elif str(element.get("sel") or ""):
            target = "document.querySelector(%s)" % _js_string(str(element["sel"]))
        else:
            box = element.get("box") or [0, 0, 0, 0]
            if len(box) != 4 or box[2] <= 0 or box[3] <= 0:
                return {"ok": False, "error": "that element has no box on screen"}
            target = "document.elementFromPoint(%d, %d)" % (
                int(box[0] + box[2] / 2), int(box[1] + box[3] / 2),
            )
        js = (
            "(() => { const el = " + target + ";"
            " if (!el) return JSON.stringify({error: 'it is no longer on the page'});"
            " const t = String(el.innerText || el.textContent || '')"
            ".replace(/\n{3,}/g, '\n\n').trim();"
            " return JSON.stringify({url: location.href, text: t.slice(0, " + str(int(max_chars)) + "),"
            " chars: t.length}); })()"
        )
        out = await self._call(
            "Runtime.evaluate",
            {"expression": js, "returnByValue": True, "awaitPromise": True},
            self._timeout,
        )
        return self._answer(out)

    async def copy_click(self, element: dict[str, Any]) -> dict[str, Any]:
        """Il bottone «Copia» della pagina, senza toccare gli appunti del telefono.

        Si mette un aggancio nella pagina che **trattiene** quel che il bottone
        copierebbe, si tocca il bottone con un dito vero, e si legge quel che ha
        trattenuto: la clipboard del telefono non entra in gioco.
        """
        hook = (
            "(() => { window.__kiraCopy = ''; if (!window.__kiraCopyHooked) {"
            " window.__kiraCopyHooked = true;"
            " document.addEventListener('copy', () => { try {"
            " const sel = String(window.getSelection ? window.getSelection().toString() : '');"
            " if (sel) window.__kiraCopy = sel; } catch (e) {} }, true);"
            " try { if (navigator.clipboard && navigator.clipboard.writeText) {"
            " navigator.clipboard.writeText = function (t) {"
            " try { window.__kiraCopy = String(t || ''); } catch (e) {}"
            " return Promise.resolve(); }; } } catch (e) {}"
            " } return JSON.stringify({ok: true}); })()"
        )
        out = await self._call(
            "Runtime.evaluate",
            {"expression": hook, "returnByValue": True, "awaitPromise": True},
            self._timeout,
        )
        armed = self._answer(out)
        if not armed.get("ok"):
            return armed
        tapped = await self.click(element)
        if not tapped.get("ok"):
            return tapped
        await self._quiet(0.4)
        read = await self._call(
            "Runtime.evaluate",
            {"expression": "String(window.__kiraCopy || '')", "returnByValue": True},
            self._timeout,
        )
        if read.get("error"):
            return {"ok": False, "error": str(read["error"])}
        return {"ok": True, "text": str((read.get("result") or {}).get("value") or "")}

    def _answer(self, out: dict[str, Any]) -> dict[str, Any]:
        """La risposta di un ``Runtime.evaluate`` che torna JSON, o l'errore."""
        if out.get("error"):
            return {"ok": False, "error": str(out["error"])}
        value = (out.get("result") or {}).get("value")
        if not isinstance(value, str):
            return {"ok": False, "error": "the page answered with nothing"}
        try:
            parsed = json.loads(value)
        except ValueError:
            return {"ok": False, "error": "the page answered with something unreadable"}
        if not isinstance(parsed, dict):
            return {"ok": False, "error": "the page answered with something unreadable"}
        if parsed.get("error"):
            return {"ok": False, "error": str(parsed["error"])}
        parsed.setdefault("ok", True)
        return parsed

    def timing_line(self) -> str:
        """I millisecondi veri di questo giro, per chi li vuole leggere."""
        if not self.timings:
            return ""
        parts = [f"{name} {ms:.0f}ms" for name, ms in self.timings]
        total = sum(ms for _, ms in self.timings)
        return ", ".join(parts) + f" (total {total:.0f}ms)"
