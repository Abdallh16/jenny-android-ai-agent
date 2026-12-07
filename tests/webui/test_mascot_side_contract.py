"""Il lato di Jenny: uno stato solo, e a sinistra si specchia.

**Fino al 24/09/2026** il lato era il ricordo di dove l'avevi lasciata: caduta
nella metà sinistra, si riagganciava a sinistra, e lì testo, fumetti e riga di
lavoro le si allineavano male. La soluzione di allora fu togliere lo stato: un
bordo solo, il destro, e un test che lo teneva fermo (niente getter, niente
chiave in ``localStorage``, niente regole ``.side-left``).

**Dal 07/12/2026** l'utente ha chiesto di poterla spostare a sinistra, con una
riga in Impostazioni e il destro come default. Il lato quindi **torna** a essere
uno stato, e questo file dice le tre cose che lo tengono onesto, cioè le
condizioni alle quali il difetto di settembre non torna:

- lo stato vive in **un posto solo** (``shared/mascot.js``, chiave
  ``jenny-mascot-side``, default ``right``), e nessun altro file legge quella
  chiave: due copie divergono;
- a sinistra il bordo è lo **specchio** del destro — ``data-jenny-side="left"``
  su ``<html>``, stesso ancoraggio in negativo, ``scaleX(-1)`` — invece di
  riallineare testo, fumetti e riga delle azioni: è il riallineamento che
  settembre aveva pagato;
- la riga delle azioni ha la sua fascia riservata in fondo alla chat
  (``--jenny-art-h``), così lei non ci finisce sopra da nessuno dei due lati.

Il resto del file è quello di prima: che il volo, lasciata dovunque, **arrivi a
piedi** al dock invece di teletrasportarsi alla scadenza — la camminata può
essere lo schermo intero — e che il gesto apri/chiuda abbia un verso solo:
verso l'interno apre.

La fisica si importa **davvero** in node, con un finto elemento e un orologio
manuale al posto di ``requestAnimationFrame``: è l'unico modo di vedere dove
finisce lei, che non ha stato leggibile da fuori se non il ``transform``.
"""

from __future__ import annotations

import json

from support.js_harness import UI, requires_node, run_js
from support.kotlin_source import ANDROID_SRC, read_source

UI_ASSETS = UI / "assets"
MASCOT_JS = UI_ASSETS / "shared" / "mascot.js"
DRAG_JS = UI_ASSETS / "shared" / "mascot-drag.js"
ANDROID = ANDROID_SRC

node = requires_node


def _mascot_js() -> str:
    return MASCOT_JS.read_text("utf-8")


def test_the_side_lives_in_one_place() -> None:
    """Uno stato, una chiave, un default: nessun altro file legge la chiave."""
    source = _mascot_js()
    assert "export function mascotSide" in source
    assert "export function setMascotSide" in source
    assert "jenny-mascot-side" in source
    assert "return s === 'left' || s === 'right' ? s : 'right'" in source, (
        "il default deve restare 'right': una macchina senza scelta non si sveglia a sinistra"
    )
    # `bootstrap.js` è l'unica seconda lettura ammessa, e non è una seconda
    # verità: gira prima del primo fotogramma, quando i moduli non sono ancora
    # importati, e scrive lo **stesso** attributo che scrive `applyMascotSide` —
    # senza, lei comparirebbe a destra e salterebbe a sinistra. Il controllo qui
    # sotto la tiene a quella forma: se un giorno legge la chiave per altro, cade.
    allowed = {MASCOT_JS.name, "bootstrap.js"}
    holders = []
    for path in sorted(UI.rglob("*")):
        if path.suffix not in {".js", ".css", ".html", ".json"} or "vendor" in path.parts:
            continue
        if path.name in allowed:
            continue
        if "jenny-mascot-side" in path.read_text(encoding="utf-8", errors="replace"):
            holders.append(path.name)
    assert holders == [], f"la chiave del lato è letta anche da {holders}"
    bootstrap = (UI_ASSETS / "bootstrap.js").read_text(encoding="utf-8")
    assert "'data-jenny-side'" in bootstrap and "jenny-mascot-side" in bootstrap, (
        "l'anti-flash del lato non c'è più: la mascotte salterebbe da un bordo all'altro"
    )


def test_the_left_side_is_the_mirror_of_the_right_one() -> None:
    """A sinistra si specchia; il testo non si riallinea (è quel che settembre
    aveva pagato) e la riga delle azioni tiene la sua fascia."""
    css = (UI_ASSETS / "mobile-style.css").read_text(encoding="utf-8")
    assert ':root[data-jenny-side="left"] .jenny-duo' in css
    assert "scaleX(-1)" in css, "al bordo sinistro deve guardare dentro, non fuori"
    assert "padding-bottom: calc(14px + var(--jenny-size) * var(--jenny-art-h))" in css, (
        "senza la fascia, la riga delle azioni finisce sotto di lei"
    )
    settings = (UI_ASSETS / "mobile-settings.js").read_text(encoding="utf-8")
    assert "data-mascot-side" in settings, "la riga in Impostazioni non c'è più"
    assert "mascotSide" in settings


def test_the_floating_mascot_has_one_edge_too() -> None:
    """La flottante è la stessa Jenny: nessun bordo sinistro, nessun lato letto."""
    flight = read_source(ANDROID / "FloatingFlight.kt")
    overlay = read_source(ANDROID / "FloatingOverlayController.kt")
    assert "dockPivotX: Float" in flight
    assert "chooseSide" not in flight
    assert "parkedRight" not in overlay
    assert "park_right" not in overlay


# ── Il volo, davvero ────────────────────────────────────────────────────────

# Un elemento finto al dock destro, un orologio manuale per rAF e timer, e un
# `fly()` che la prende, la trascina lungo `path` e la lascia andare. Ritorna
# l'ultimo `transform` disegnato prima della fine del volo, quanto tempo è
# passato, e le chiamate a `setOut`.
_HARNESS = r"""
import assert from 'node:assert/strict';
globalThis.window = globalThis;
globalThis.localStorage = {
  _s: new Map(), getItem(k) { return this._s.get(k) ?? null; },
  setItem(k, v) { this._s.set(k, String(v)); }, removeItem(k) { this._s.delete(k); },
};
globalThis.document = {
  documentElement: { style: { setProperty() {} } },
  addEventListener() {}, hidden: false,
};
let clock = 0;
let frames = [];
globalThis.performance = { now: () => clock };
globalThis.requestAnimationFrame = (cb) => { frames.push(cb); return frames.length; };
globalThis.cancelAnimationFrame = () => {};
globalThis.setTimeout = () => 0;
globalThis.clearTimeout = () => {};

const { bindMascotDrag } = await import(DRAG_URL);

const classes = () => {
  const s = new Set();
  return { add: (...c) => c.forEach((x) => s.add(x)), remove: (...c) => c.forEach((x) => s.delete(x)),
           toggle: (c, on) => (on ?? !s.has(c)) ? s.add(c) : s.delete(c), contains: (c) => s.has(c) };
};

function fly(vw, path, { out = false, squash = false } = {}) {
  globalThis.innerWidth = vw;
  globalThis.innerHeight = 640;
  const size = 120;
  const left = vw - size + size * 0.469;  // ancoraggio docked, come nel CSS
  const handlers = {};
  const el = {
    classList: classes(),
    addEventListener: (t, fn) => { handlers[t] = fn; },
    getBoundingClientRect: () => ({ left, top: 400, width: size, height: size }),
    setPointerCapture() {}, blur() {},
  };
  const pose = () => ({ classList: classes() });
  // Ogni transform scritto si registra: quello che conta è l'ultimo non vuoto,
  // cioè l'ultimo passo disegnato prima che endFlight() lo azzeri.
  let last = '';
  const drawn = [];
  const style = {};
  Object.defineProperty(style, 'transform', {
    get: () => '', set: (v) => { if (v) { last = v; drawn.push(v); } },
  });
  const fly = { style };
  const setOutCalls = [];
  let ended = false;
  bindMascotDrag({
    el, fly,
    flyPose: { hang: pose(), fall: pose(), ground: pose(), walk1: pose(), walk2: pose() },
    isOut: () => out,
    setOut: (v) => setOutCalls.push(v),
    onFlightEnd: () => { ended = true; },
    squash: () => squash,
  });
  const pump = (n) => {
    for (let i = 0; i < n && frames.length; i++) {
      clock += 16;
      const due = frames; frames = [];
      due.forEach((cb) => cb(clock));
    }
  };
  const ev = (x, y) => ({ clientX: x, clientY: y, pointerId: 1, preventDefault() {} });
  const [x0, y0] = path[0];
  handlers.pointerdown(ev(x0, y0));
  for (const [x, y] of path.slice(1)) { handlers.pointermove(ev(x, y)); pump(20); }
  const [xe, ye] = path[path.length - 1];
  const releasedAt = clock;
  handlers.pointerup(ev(xe, ye));
  for (let i = 0; i < 2000 && !ended; i++) pump(1);
  assert.ok(ended, 'il volo non è mai finito');
  const [tx] = (last.match(/translate\(([-\d.]+)px/) || [, 'NaN']).slice(1).map(Number);
  return { tx, ms: clock - releasedAt, setOutCalls, drawn };
}
"""


def _run_flight(source: str) -> None:
    script = _HARNESS.replace("DRAG_URL", json.dumps(DRAG_JS.as_uri())) + source
    run_js(script, timeout=30)


@node
def test_dropped_at_the_left_edge_she_walks_all_the_way_back() -> None:
    """Uno schermo largo: la camminata supera i 6 s, e lei deve arrivare lo stesso."""
    _run_flight("""
const r = fly(1000, [[1000 - 30, 450], [600, 420], [200, 380], [20, 380]]);
// Arrivata vuol dire: l'ultimo passo disegnato è sul dock (entro i 5 px della
// condizione d'arrivo), non a metà schermo dove la lascerebbe uno snap.
assert.ok(Math.abs(r.tx) < 6, `si è fermata a ${r.tx}px dal dock`);
assert.ok(r.ms > 6000, `il volo è durato ${r.ms} ms: troppo poco per aver camminato`);
// Attraversare lo schermo non la apre.
assert.deepEqual(r.setOutCalls, []);
""")


@node
def test_on_the_phone_too_she_lands_on_the_right() -> None:
    """Il Titan 2 (575 px CSS): lasciata a sinistra, torna al dock destro."""
    _run_flight("""
const r = fly(575, [[575 - 30, 450], [300, 400], [40, 380]]);
assert.ok(Math.abs(r.tx) < 6, `si è fermata a ${r.tx}px dal dock`);
assert.deepEqual(r.setOutCalls, []);
""")


@node
def test_pulling_inward_a_little_still_opens_her() -> None:
    """Il verso del gesto è uno: tirarla un po' verso l'interno la apre."""
    _run_flight("""
const r = fly(575, [[575 - 30, 450], [575 - 90, 450], [575 - 110, 450]]);
assert.deepEqual(r.setOutCalls, [true]);
""")


@node
def test_pulled_toward_the_edge_she_stays_out() -> None:
    """Fuori, tirarla verso il bordo la rimetteva via — e con la chat aperta
    sopra una pagina la chiudeva. Adesso torna dove stava."""
    _run_flight("""
const r = fly(575, [[575 - 60, 450], [575 - 20, 450], [575 - 5, 450]], { out: true });
assert.ok(Math.abs(r.tx) < 6, `si è fermata a ${r.tx}px dal suo posto`);
assert.deepEqual(r.setOutCalls, []);
""")


@node
def test_flung_across_the_screen_she_walks_back_out() -> None:
    """Lasciata nella metà sinistra mentre era fuori: torna fuori, non al bordo."""
    _run_flight("""
const r = fly(575, [[575 - 60, 450], [300, 400], [40, 380]], { out: true });
assert.ok(Math.abs(r.tx) < 6, `si è fermata a ${r.tx}px dal suo posto`);
assert.deepEqual(r.setOutCalls, []);
""")


@node
def test_squash_and_stretch_leaves_the_flight_where_it_was() -> None:
    """La deformazione si disegna sopra la fisica e non la tocca: stesso arrivo,
    stessa durata, stessa decisione. E resta sugli assi del disegno: ogni passo
    comincia dalla posizione, e nessuna rotazione viene dopo una scala."""
    _run_flight("""
const path = [[575 - 30, 450], [300, 300], [200, 120], [260, 100]];
const plain = fly(575, path);
const soft = fly(575, path, { squash: true });
assert.equal(soft.tx, plain.tx);
assert.equal(soft.ms, plain.ms);
assert.deepEqual(soft.setOutCalls, plain.setOutCalls);
assert.ok(plain.drawn.every((t) => !t.includes('scale(')), 'senza deformazione non si deforma');
assert.ok(soft.drawn.some((t) => t.includes('scale(')), 'non si e mai deformata');
for (const t of soft.drawn) {
  assert.match(t, /^translate\\(/, t);
  assert.doesNotMatch(t, /scale\\([^)]*\\).*rotate\\(/, t);
}
""")


def test_the_floating_mascot_parks_on_the_chosen_side() -> None:
    """La Jenny flottante segue lo stesso bordo della casa.

    L'08/12/2026 l'utente l'ha detto per la terza volta: «لسه الماسكوت مش بيروح
    شمال». La casa era gia' giusta — `data-jenny-side` sposta e specchia lo
    sprite, misurato in Chrome (`left: -30px`, `scaleX(-1)` contro `left: 270px`
    a destra) — ma la flottante non aveva **nessuna** nozione di bordo: il suo
    parcheggio era `width - size + hidden`, sempre il destro, e l'impostazione
    non le arrivava. Questo test tiene insieme i due pezzi che la fanno
    arrivare: il ponte e il parcheggio specchiato.
    """
    from support.kotlin_source import ANDROID_SRC, read_source

    controller = read_source(ANDROID_SRC / "FloatingOverlayController.kt")
    # Il parcheggio si specchia, e in un posto solo (bolla in chat compresa).
    assert "return if (mascotOnLeft) width - right - size else right" in controller
    # Il bordo si ricorda: una finestra rimontata non torna a destra.
    assert 'private const val PREF_SIDE = "mascot_side"' in controller
    assert 'mascotOnLeft = prefs.getString(PREF_SIDE, null) == "left"' in controller
    assert "fun setMascotSide(side: String)" in controller

    activity = read_source(ANDROID_SRC / "MainActivity.kt")
    assert '"setMascotSide" -> setMascotSide(a.getString(0))' in activity
    assert "FloatingOverlayController.setMascotSide(side)" in activity

    # E la SPA lo spinge: senza questa riga il ponte esiste e nessuno lo chiama.
    mascot_js = (UI_ASSETS / "shared" / "mascot.js").read_text(encoding="utf-8")
    assert "window.JennyNative?.setMascotSide?.(side)" in mascot_js
    bridge_js = (UI_ASSETS / "shared" / "native-bridge.js").read_text(encoding="utf-8")
    assert "'setMascotSide'," in bridge_js
