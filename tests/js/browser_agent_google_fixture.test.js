// La pagina che il 07/12/2026 ha rotto il browser dell'app, rifatta in piccolo:
// l'editor di Google AI Studio.
//
// Perche' esiste. Sul telefono l'utente apriva AI Studio, vedeva il campo e il
// bottone, e non riusciva a scrivere ne' a premere: il campo e' un
// `contenteditable` **dentro uno shadow root**, l'input e' controllato (il suo
// valore vive nello stato della pagina e torna indietro al render successivo), e
// il bottone c'e' ma resta spento finche' il loro JavaScript non e' arrivato. Il
// banco `browser_agent.test.js` non poteva vederlo: il suo DOM finto non ha
// shadow root, non ha eventi veri e non ha un tracker dei valori.
//
// Qui il motore di pagina vero gira in jsdom, con le tre librerie compilate
// installate come le installa l'app (`res/raw/browser_lib.js`), e le prove sono
// le cinque cose che sul telefono non funzionavano. Si lancia due volte: col
// motore di prima deve fallire, con quello nuovo deve passare.
//
//   node tests/js/browser_agent_google_fixture.test.js
//   KIRA_AGENT_JS=/tmp/prima.js node tests/js/browser_agent_google_fixture.test.js
//
// jsdom non e' una dipendenza del repo: senza, il test che lo lancia si salta.

'use strict';

const fs = require('fs');
const path = require('path');

const { JSDOM } = require('jsdom');

const RAW = path.join(__dirname, '..', '..', 'android', 'app', 'src', 'main', 'res', 'raw');
const AGENT = process.env.KIRA_AGENT_JS || path.join(RAW, 'browser_agent.js');
const LIB = process.env.KIRA_LIB_JS || path.join(RAW, 'browser_lib.js');

// ------------------------------------------------------------------ il banco

let checks = 0;
let failures = 0;

function check(name, ok, detail) {
  checks++;
  if (ok) {
    console.log(`ok ${checks} - ${name}`);
    return;
  }
  failures++;
  console.log(`FAIL ${checks} - ${name}${detail ? ` — ${detail}` : ''}`);
}

// La pagina. Un `contenteditable` senza `role` dentro uno shadow root (come
// l'editor di AI Studio), un input controllato con il tracker dei valori come lo
// mette React, un bottone che si accende dopo l'idratazione, un altro bottone che
// un overlay copre.
const HTML = `<!doctype html><html><head><title>AI Studio</title></head><body>
  <header role="banner"><h1>Google AI Studio</h1></header>
  <main>
    <div id="editor-host"></div>
    <form id="prompt-form"><input id="prompt-input" aria-label="Prompt"></form>
    <div id="toolbar">
      <button id="run" disabled>Run</button>
      <button id="settings">Settings</button>
    </div>
    <div id="overlay"></div>
    <div id="result" role="status"></div>
  </main>
</body></html>`;

const FIXTURE = `
(function () {
  var host = document.getElementById('editor-host');
  var root = host.attachShadow({ mode: 'open' });
  root.innerHTML = '<div id="editor" contenteditable="true" aria-label="Enter a prompt"></div>';
  window.__editor = root.getElementById('editor');

  // L'input controllato. Il valore vive nello stato, e un evento 'input' che
  // arriva quando il tracker e' gia' allineato viene ignorato: e' esattamente
  // perche' \`el.value = testo\` non basta, e perche' serve il setter nativo.
  var input = document.getElementById('prompt-input');
  var proto = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
  window.__state = '';
  window.__tracker = '';
  Object.defineProperty(input, 'value', {
    configurable: true,
    get: function () { return proto.get.call(this); },
    set: function (v) { window.__tracker = String(v); proto.set.call(this, v); }
  });
  input.addEventListener('input', function () {
    var cur = proto.get.call(input);
    if (cur === window.__tracker) { return; }
    window.__state = cur;
    window.__tracker = cur;
  });
  window.__render = function () { proto.set.call(input, window.__state); };

  // Il bottone che si accende quando il loro JavaScript e' arrivato.
  var run = document.getElementById('run');
  window.__runClicks = 0;
  run.addEventListener('click', function () {
    window.__runClicks++;
    document.getElementById('result').textContent = 'running';
  });
  setTimeout(function () { run.disabled = false; }, 150);

  var settings = document.getElementById('settings');
  window.__settingsClicks = 0;
  settings.addEventListener('click', function () { window.__settingsClicks++; });

  // L'overlay: c'e' sempre nel DOM, ma copre solo quando la pagina lo accende.
  var overlay = document.getElementById('overlay');
  window.__showOverlay = function (on) {
    overlay.style.display = on ? 'block' : 'none';
    window.__topElement = on ? overlay : null;
  };
  window.__showOverlay(false);
})();
`;

// Quello che jsdom non ha e una WebView si': misure, scorrimento, fuoco,
// `isContentEditable`, `elementFromPoint` e `execCommand`.
function installLayout(w) {
  const box = (left, top, width, height) => ({
    left, top, width, height, right: left + width, bottom: top + height,
    x: left, y: top, toJSON() { return {}; },
  });
  w.Element.prototype.getBoundingClientRect = function () {
    if (this.hasAttribute && this.hasAttribute('data-zero')) return box(0, 0, 0, 0);
    if (this.id === 'overlay') return box(0, 0, 360, 800);
    return box(10, 10, 80, 24);
  };
  w.Element.prototype.scrollIntoView = function () {};
  w.scrollBy = function () {};

  // jsdom non ha `isContentEditable` (la WebView si'): un antenato con
  // `contenteditable` diverso da "false".
  Object.defineProperty(w.HTMLElement.prototype, 'isContentEditable', {
    configurable: true,
    get() {
      const host = this.closest ? this.closest('[contenteditable]') : null;
      return !!host && host.getAttribute('contenteditable') !== 'false';
    },
  });

  // Il fuoco: jsdom considera focalizzabili solo i controlli, un
  // `<div contenteditable>` no. La WebView lo mette a fuoco, e senza questo
  // l'editor non riceverebbe mai un `execCommand`.
  const realActive = Object.getOwnPropertyDescriptor(w.Document.prototype, 'activeElement');
  Object.defineProperty(w.Document.prototype, 'activeElement', {
    configurable: true,
    get() { return w.__active || realActive.get.call(this); },
  });
  w.HTMLElement.prototype.focus = function () { w.__active = this; };
  w.HTMLElement.prototype.blur = function () { if (w.__active === this) w.__active = null; };

  // Nessun layout in jsdom: l'elemento in cima lo decide la prova.
  w.document.elementFromPoint = function () { return w.__topElement || null; };

  // `execCommand('insertText')`: e' la strada con cui `text-field-edit` scrive
  // nei campi, e in una WebView produce un `input` vero — quello che vedono
  // React, ProseMirror e Lexical. Il setter e' quello **nativo**: il tracker
  // della pagina resta indietro, che e' il punto.
  w.document.execCommand = function (cmd, _ui, value) {
    if (w.__execCommandBroken) return false;
    const el = w.document.activeElement;
    if (!el) return false;
    if (cmd === 'selectAll') return true;
    if (cmd !== 'insertText' && cmd !== 'delete') return false;
    const body = cmd === 'delete' ? '' : String(value == null ? '' : value);
    const tag = el.tagName.toLowerCase();
    if (tag === 'input' || tag === 'textarea') {
      const proto = tag === 'textarea'
        ? w.HTMLTextAreaElement.prototype
        : w.HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, body);
    } else if (el.isContentEditable) {
      el.textContent = body;
    } else {
      return false;
    }
    el.dispatchEvent(new w.InputEvent('input', {
      bubbles: true, inputType: 'insertText', data: body,
    }));
    return true;
  };
}

function page() {
  const dom = new JSDOM(HTML, {
    url: 'https://aistudio.google.com/app/prompt/new',
    runScripts: 'outside-only',
    pretendToBeVisual: true,
  });
  installLayout(dom.window);
  dom.window.eval(FIXTURE);
  return dom.window;
}

// Il motore, eseguito come lo esegue `JennyBrowserBridge.runAgent`: le librerie
// installate una volta per documento, poi il motore con gli argomenti al posto
// di `__ARGS__`. Nessuna scorciatoia: si legge il file vero.
const LIB_SRC = fs.readFileSync(LIB, 'utf8');
const AGENT_SRC = fs.readFileSync(AGENT, 'utf8');
const INSTALL = `(function(){try{if(!window.__kiraLib){${LIB_SRC}}}catch(e){}})();\n`;

function runner(w) {
  return function run(args) {
    const raw = w.eval(INSTALL + AGENT_SRC.replace('__ARGS__', JSON.stringify(args)));
    if (typeof raw !== 'string') return { error: `the engine returned ${typeof raw}` };
    try {
      return JSON.parse(raw);
    } catch (e) {
      return { error: `unparseable answer: ${String(raw).slice(0, 120)}` };
    }
  };
}

// Il ref di un elemento, per nome accessibile: dall'indice che lo snapshot
// restituisce a parte (non arriva al modello), o dalla riga di testo.
function refFor(shot, name) {
  const index = shot.index || {};
  for (const ref of Object.keys(index)) {
    const entry = index[ref];
    if (Array.isArray(entry) && String(entry[1]).includes(name)) return ref;
  }
  const line = String(shot.text || '')
    .split('\n')
    .find((l) => l.includes(name));
  const m = line && line.match(/\[(\d+:[a-z0-9]+)\]/i);
  return m ? m[1] : '';
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function main() {
  const w = page();
  const run = runner(w);

  // 1. Lo snapshot attraversa lo shadow root e trova l'editor.
  const shot = run({ op: 'snapshot', mode: 'full', filter: '', maxChars: 4000, version: 1 });
  const text = String(shot.text || '');
  check(
    'the snapshot reaches the prompt editor inside the shadow root',
    /Enter a prompt/.test(text) && /textbox/i.test(text),
    shot.error || JSON.stringify(text).slice(0, 300),
  );
  const editorRef = refFor(shot, 'Enter a prompt');
  check('the editor has a ref to act on', !!editorRef, text.slice(0, 200));

  // 2. Si scrive nell'editor contenteditable: il testo arriva e resta.
  const typed = run({
    op: 'act',
    steps: [{ action: 'type', ref: editorRef, text: 'a cat riding a bicycle' }],
  });
  const typedStep = (typed.results || [])[0] || {};
  check(
    'typing into the contenteditable editor works',
    typedStep.ok === true && w.__editor.textContent === 'a cat riding a bicycle',
    typed.error || JSON.stringify(typedStep).slice(0, 300),
  );

  // 3. L'input controllato: dopo il render della pagina il testo c'e' ancora.
  const shot2 = run({ op: 'snapshot', mode: 'full', filter: 'Prompt', maxChars: 4000, version: 1 });
  const inputRef = refFor(shot2, 'Prompt');
  const typed2 = run({ op: 'act', steps: [{ action: 'type', ref: inputRef, text: 'hello' }] });
  const typed2Step = (typed2.results || [])[0] || {};
  w.__render(); // il render successivo della pagina
  check(
    'the controlled input keeps the text after the page re-renders',
    typed2Step.ok === true && w.__state === 'hello' && w.document.getElementById('prompt-input').value === 'hello',
    typed2.error || `ok=${typed2Step.ok} state="${w.__state}" value="${w.document.getElementById('prompt-input').value}"`,
  );

  // 4. Il bottone spento: lo si dice, si aspetta, e quando si accende si preme.
  const shot3 = run({ op: 'snapshot', mode: 'full', filter: 'Run', maxChars: 4000, version: 1 });
  const runRef = refFor(shot3, 'Run');
  const early = run({ op: 'probe', ref: runRef });
  check(
    'a disabled button is reported as not ready, with the reason',
    early.found === true && early.ready === false && /disabled/.test(String(early.why)),
    JSON.stringify(early).slice(0, 200),
  );
  const tooEarly = run({ op: 'act', steps: [{ action: 'click', ref: runRef }] });
  const earlyStep = (tooEarly.results || [])[0] || {};
  check(
    'clicking it before hydration fails and says why, instead of a silent ok',
    earlyStep.ok === false && /disabled/.test(String(earlyStep.error)),
    JSON.stringify(earlyStep).slice(0, 200),
  );

  await sleep(250); // il loro JavaScript arriva
  const later = run({ op: 'probe', ref: runRef });
  check('after hydration the same probe says ready', later.ready === true, JSON.stringify(later).slice(0, 200));

  const clicked = run({ op: 'act', steps: [{ action: 'click', ref: runRef }] });
  const clickStep = (clicked.results || [])[0] || {};
  const marks = clickStep.marks || {};
  // L'osservatore delle mutazioni chiama la sua callback in un microtask, e una
  // WebView la consegna prima della chiamata successiva: qui si lascia passare
  // un giro, come fra due comandi.
  await sleep(20);
  const settled = run({ op: 'settle' });
  check(
    'the click lands and the page reacts (marks compared with settle)',
    clickStep.ok === true && w.__runClicks === 1
      && Number(settled.muts) !== Number(marks.muts),
    JSON.stringify({ step: clickStep, settled }).slice(0, 300),
  );

  // 5. Il bottone coperto: non si preme e lo si dice, con chi sta sopra.
  const shot4 = run({ op: 'snapshot', mode: 'full', filter: 'Settings', maxChars: 4000, version: 1 });
  const settingsRef = refFor(shot4, 'Settings');
  w.__showOverlay(true);
  const covered = run({ op: 'act', steps: [{ action: 'click', ref: settingsRef }] });
  const coveredStep = (covered.results || [])[0] || {};
  check(
    'a covered button is refused, naming what is on top of it',
    coveredStep.ok === false && /on top of it/.test(String(coveredStep.error)) && w.__settingsClicks === 0,
    JSON.stringify(coveredStep).slice(0, 300),
  );
  w.__showOverlay(false);
  const clear = run({ op: 'act', steps: [{ action: 'click', ref: settingsRef }] });
  check(
    'without the overlay the same click works',
    ((clear.results || [])[0] || {}).ok === true && w.__settingsClicks === 1,
    JSON.stringify(clear).slice(0, 200),
  );

  // 6. La via di ritorno: con `engine: "v1"` il motore e' quello di prima, e
  //    l'editor nello shadow root non c'e'. Se un giorno il nuovo peggiora
  //    qualcosa su un telefono, si torna indietro da configurazione.
  const old = runner(page());
  const oldShot = old({ op: 'snapshot', mode: 'full', filter: '', maxChars: 4000, version: 1, engine: 'v1' });
  check(
    'engine v1 restores the old page engine (no shadow DOM)',
    !/Enter a prompt/.test(String(oldShot.text || '')),
    JSON.stringify(String(oldShot.text || '')).slice(0, 200),
  );

  console.log(`\n${checks - failures}/${checks} checks passed (engine: ${path.basename(AGENT)})`);
  if (failures) process.exitCode = 1;
}

main().catch((e) => {
  console.error(e && e.stack ? e.stack : e);
  process.exitCode = 1;
});
