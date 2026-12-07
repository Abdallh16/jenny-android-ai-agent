// Il motore di pagina di Kira (`res/raw/browser_agent.js`) eseguito davvero,
// contro un DOM finto ma vero abbastanza.
//
// Perche' esiste: il 07/12/2026 l'utente ha provato a cliccare e a scrivere
// dentro la pagina e ha ricevuto «isDisabled is not defined». Il guard era
// stato aggiunto a `act()` e la funzione che chiamava non era mai stata
// scritta. Nessun test lo vedeva: il file veniva letto, non eseguito. Qui ogni
// operazione passa dal motore, quindi un identificatore che non esiste diventa
// un test rosso invece di una frase sul telefono.
//
// Nessuna dipendenza: `node tests/js/browser_agent.test.js`. Il DOM e' uno
// scheletro con quello che serve al motore (attributi, testo, rettangoli,
// selettori semplici) e niente di piu'.

'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SCRIPT = path.join(__dirname, '..', '..', 'android', 'app', 'src', 'main', 'res', 'raw', 'browser_agent.js');

// ------------------------------------------------------------------ selettori

// Solo le forme che il motore usa: tag, [attr], [attr="v"], :not(...), e le
// liste separate da virgola. Niente combinatori, niente discendenti: chi
// scrivesse `div p` qui otterrebbe un errore, non un falso positivo.
function parseCompound(text) {
  const parts = [];
  let rest = text.trim();
  const tagMatch = rest.match(/^([A-Za-z][\w-]*|\*)/);
  if (tagMatch) {
    parts.push({ tag: tagMatch[1].toLowerCase() });
    rest = rest.slice(tagMatch[0].length);
  }
  while (rest.length) {
    const not = rest.match(/^:not\(([^)]*)\)/);
    if (not) {
      parts.push({ not: parseCompound(not[1]) });
      rest = rest.slice(not[0].length);
      continue;
    }
    const attr = rest.match(/^\[\s*([\w-]+)\s*(?:=\s*(?:"([^"]*)"|'([^']*)'|([^\]]*)))?\s*\]/);
    if (attr) {
      parts.push({ attr: attr[1], value: attr[2] !== undefined ? attr[2] : (attr[3] !== undefined ? attr[3] : attr[4]) });
      rest = rest.slice(attr[0].length);
      continue;
    }
    throw new Error('selector unsupported by the fixture: ' + text);
  }
  return parts;
}

function parseSelector(selector) {
  return String(selector).split(',').map((s) => parseCompound(s));
}

function matchesCompound(el, parts) {
  for (const p of parts) {
    if (p.tag && p.tag !== '*' && el.tagName.toLowerCase() !== p.tag) return false;
    if (p.attr !== undefined) {
      if (!el.hasAttribute(p.attr)) return false;
      if (p.value !== undefined && String(el.getAttribute(p.attr)) !== String(p.value)) return false;
    }
    if (p.not) {
      if (matchesCompound(el, p.not)) return false;
    }
  }
  return true;
}

function matches(el, selector) {
  return parseSelector(selector).some((parts) => matchesCompound(el, parts));
}

// ------------------------------------------------------------------ DOM finto

class Event {
  constructor(type, init) {
    this.type = type;
    this.bubbles = !!(init && init.bubbles);
    this.defaultPrevented = false;
  }
  preventDefault() {
    this.defaultPrevented = true;
  }
}

class KeyboardEvent extends Event {
  constructor(type, init) {
    super(type, init);
    this.key = (init && init.key) || '';
  }
}

class Element {
  constructor(tag, attrs) {
    this.tagName = String(tag).toUpperCase();
    this.attributes = Object.assign({}, attrs || {});
    this.children = [];
    this.parentElement = null;
    this.text = '';
    this.rect = { top: 20, left: 0, width: 120, height: 24, bottom: 44, right: 120 };
    this.hidden = false;
    this.listeners = {};
    this.focused = false;
    this.submitted = false;
    this.clicked = 0;
    this.scrolledIntoView = 0;
    this._value = '';
    this.checked = false;
    this.options = [];
    this.selectedIndex = -1;
    this.ownerDocument = null;
  }

  get isConnected() {
    let node = this;
    while (node.parentElement) node = node.parentElement;
    return node === (this.ownerDocument && this.ownerDocument.body);
  }

  get id() {
    return this.attributes.id || '';
  }

  get type() {
    return (this.attributes.type || '').toLowerCase();
  }

  get disabled() {
    return Object.prototype.hasOwnProperty.call(this.attributes, 'disabled');
  }

  get isContentEditable() {
    return String(this.attributes.contenteditable || '') === 'true';
  }

  get form() {
    let node = this.parentElement;
    while (node) {
      if (node.tagName === 'FORM') return node;
      node = node.parentElement;
    }
    return null;
  }

  get value() {
    if (this.tagName === 'OPTION' && this.attributes.value !== undefined) return String(this.attributes.value);
    if (this._value !== '' || this.tagName === 'INPUT' || this.tagName === 'TEXTAREA') return this._value;
    return '';
  }

  set value(v) {
    this._value = String(v);
  }

  getAttribute(name) {
    const key = String(name).toLowerCase();
    if (key === 'value') return this._value === '' ? null : this._value;
    return Object.prototype.hasOwnProperty.call(this.attributes, key) ? String(this.attributes[key]) : null;
  }

  setAttribute(name, value) {
    this.attributes[String(name).toLowerCase()] = String(value);
  }

  removeAttribute(name) {
    delete this.attributes[String(name).toLowerCase()];
  }

  hasAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this.attributes, String(name).toLowerCase());
  }

  appendChild(child) {
    child.parentElement = this;
    child.ownerDocument = this.ownerDocument;
    this.children.push(child);
    return child;
  }

  removeChild(child) {
    this.children = this.children.filter((c) => c !== child);
    child.parentElement = null;
    return child;
  }

  get textContent() {
    let out = this.text;
    for (const child of this.children) out += child.textContent;
    return out;
  }

  set textContent(value) {
    this.children = [];
    this.text = String(value);
  }

  get innerText() {
    return this.hidden ? '' : this.textContent;
  }

  getBoundingClientRect() {
    if (this.hidden) return { top: 0, left: 0, width: 0, height: 0, bottom: 0, right: 0 };
    return this.rect;
  }

  checkVisibility() {
    return !this.hidden;
  }

  closest(selector) {
    let node = this;
    while (node) {
      if (node instanceof Element && matches(node, selector)) return node;
      node = node.parentElement;
    }
    return null;
  }

  querySelectorAll(selector) {
    const out = [];
    const walk = (node) => {
      for (const child of node.children) {
        if (matches(child, selector)) out.push(child);
        walk(child);
      }
    };
    walk(this);
    return out;
  }

  querySelector(selector) {
    return this.querySelectorAll(selector)[0] || null;
  }

  cloneNode(deep) {
    const copy = new Element(this.tagName.toLowerCase(), this.attributes);
    copy.text = this.text;
    copy._value = this._value;
    copy.rect = this.rect;
    copy.hidden = this.hidden;
    if (deep) for (const child of this.children) copy.appendChild(child.cloneNode(true));
    return copy;
  }

  addEventListener(type, fn) {
    (this.listeners[type] = this.listeners[type] || []).push(fn);
  }

  dispatchEvent(event) {
    for (const fn of this.listeners[event.type] || []) fn.call(this, event);
    if (event.bubbles && this.parentElement) this.parentElement.dispatchEvent(event);
    return !event.defaultPrevented;
  }

  click() {
    this.clicked += 1;
    if (this.disabled) return;
    this.dispatchEvent(new Event('click', { bubbles: true }));
  }

  focus() {
    if (this.ownerDocument) this.ownerDocument.activeElement = this;
    this.focused = true;
  }

  scrollIntoView() {
    this.scrolledIntoView += 1;
  }

  requestSubmit() {
    this.submitted = true;
  }

  submit() {
    this.submitted = true;
  }
}

class Document {
  constructor() {
    this.body = new Element('body');
    this.body.ownerDocument = this;
    this.title = 'Fixture';
    this.activeElement = this.body;
    this.listeners = {};
  }

  createElement(tag) {
    const el = new Element(tag);
    el.ownerDocument = this;
    return el;
  }

  getElementById(id) {
    const found = this.body.querySelectorAll('[id]').find((el) => el.getAttribute('id') === String(id));
    return found || null;
  }

  querySelector(selector) {
    return this.body.querySelector(selector);
  }

  querySelectorAll(selector) {
    return this.body.querySelectorAll(selector);
  }

  addEventListener(type, fn) {
    (this.listeners[type] = this.listeners[type] || []).push(fn);
  }

  getSelection() {
    return '';
  }
}

function buildFixture() {
  const doc = new Document();
  const add = (parent, tag, attrs, text) => {
    const el = doc.createElement(tag);
    Object.assign(el.attributes, attrs || {});
    el.text = text || '';
    parent.appendChild(el);
    return el;
  };

  const form = add(doc.body, 'form', { id: 'f', role: 'form', 'aria-label': 'Search the site' });
  const field = add(form, 'input', { id: 'q', type: 'search', placeholder: 'Search', 'aria-label': 'Search' });
  const go = add(form, 'button', { id: 'go', type: 'submit' }, 'Find');

  const link = add(doc.body, 'a', { id: 'link', href: '/page/read-more' }, 'Read more');
  const pay = add(doc.body, 'button', { id: 'pay', disabled: '' }, 'Pay now');
  const gone = add(doc.body, 'button', { id: 'gone', 'aria-disabled': 'true' }, 'Send');

  const fieldset = add(doc.body, 'fieldset', { id: 'fs', disabled: '' });
  const inside = add(fieldset, 'input', { id: 'fs-in', type: 'text', 'aria-label': 'Inside a disabled fieldset' });

  const select = add(doc.body, 'select', { id: 'size', 'aria-label': 'Size' });
  const small = add(select, 'option', { value: 's' }, 'Small');
  const large = add(select, 'option', { value: 'l' }, 'Large');
  select.options = [small, large];
  select.selectedIndex = 0;

  const pw = add(doc.body, 'input', { id: 'pw', type: 'password', 'aria-label': 'Password' });
  const article = add(doc.body, 'article', {}, '');
  add(article, 'p', {}, 'Il testo della pagina, quello che si legge.');

  return { doc, form, field, go, link, pay, gone, fieldset, inside, select, pw, article };
}

// ------------------------------------------------------------------ motore

function makeSandbox(doc) {
  const sandbox = {};
  const window = {
    innerHeight: 800,
    innerWidth: 360,
    scrollY: 0,
    scrollBy(dx, dy) {
      window.scrollY += dy;
    },
    addEventListener() {},
    document: doc,
    location: { href: 'https://example.test/' },
    navigator: { clipboard: { writeText() { return Promise.resolve(); } } },
  };
  doc.defaultView = window;
  sandbox.window = window;
  sandbox.document = doc;
  sandbox.location = window.location;
  sandbox.navigator = window.navigator;
  sandbox.getComputedStyle = () => ({ overflow: 'visible', overflowY: 'visible', display: 'block', visibility: 'visible', opacity: '1' });
  sandbox.Event = Event;
  sandbox.KeyboardEvent = KeyboardEvent;
  sandbox.JSON = JSON;
  sandbox.String = String;
  sandbox.Number = Number;
  sandbox.Math = Math;
  sandbox.Array = Array;
  sandbox.Object = Object;
  sandbox.Promise = Promise;
  sandbox.decodeURIComponent = decodeURIComponent;
  sandbox.console = console;
  return sandbox;
}

const SOURCE = fs.readFileSync(SCRIPT, 'utf8');

// Il segnaposto compare una volta sola nel file vero; qui si sostituisce la
// stessa occorrenza, con gli argomenti del passo.
function run(sandbox, args) {
  if (!/__ARGS__/.test(SOURCE)) throw new Error('the injected script has no __ARGS__ placeholder');
  const code = SOURCE.replace('__ARGS__', JSON.stringify(args));
  const raw = vm.runInNewContext(code, sandbox, { timeout: 5000 });
  if (typeof raw !== 'string') throw new Error('the script returned ' + typeof raw + ', not a JSON string');
  return JSON.parse(raw);
}

// ------------------------------------------------------------------ test

let failures = 0;
let checks = 0;

function check(name, fn) {
  checks += 1;
  try {
    fn();
    process.stdout.write('ok   ' + name + '\n');
  } catch (err) {
    failures += 1;
    process.stdout.write('FAIL ' + name + '\n     ' + (err && err.message ? err.message : err) + '\n');
  }
}

function assert(cond, message) {
  if (!cond) throw new Error(message);
}

function assertNoUndefined(payload, where) {
  const text = JSON.stringify(payload);
  assert(!/is not defined/.test(text), where + ' hit an undefined identifier: ' + text.slice(0, 300));
  assert(!/is not a function/.test(text), where + ' called something that is not a function: ' + text.slice(0, 300));
}

const { doc, form, field, go, link, pay, gone, fieldset, inside, select, pw, article } = buildFixture();
const sandbox = makeSandbox(doc);

let snapshot = null;
let refs = {};

check('snapshot runs and returns refs for the actionable elements', () => {
  snapshot = run(sandbox, { op: 'snapshot', maxChars: 4000, version: 1 });
  assertNoUndefined(snapshot, 'snapshot');
  assert(!snapshot.error, 'snapshot returned an error: ' + snapshot.error);
  assert(snapshot.refs >= 4, 'expected several refs, got ' + snapshot.refs);
  assert(/textbox|searchbox/.test(snapshot.text), 'no textbox line in the snapshot: ' + snapshot.text);
  for (const ref of Object.keys(snapshot.index || {})) {
    refs[snapshot.index[ref][1] || ref] = ref;
  }
  refs.byName = (name) => {
    for (const ref of Object.keys(snapshot.index || {})) {
      if ((snapshot.index[ref][1] || '') === name) return ref;
    }
    return null;
  };
});

const refFor = (name) => refs.byName(name);

check('click on a plain button succeeds', () => {
  const ref = refFor('Find');
  assert(ref, 'no ref for the Find button in ' + JSON.stringify(snapshot.index));
  const out = run(sandbox, { op: 'act', steps: [{ action: 'click', ref }] });
  assertNoUndefined(out, 'click');
  assert(out.results[0].ok, 'click failed: ' + JSON.stringify(out.results[0]));
  assert(go.clicked > 0, 'the button was never clicked');
});

check('click on a disabled button fails with a real reason', () => {
  const ref = refFor('Pay now');
  assert(ref, 'no ref for the disabled button in ' + JSON.stringify(snapshot.index));
  const out = run(sandbox, { op: 'act', steps: [{ action: 'click', ref }] });
  assertNoUndefined(out, 'click on disabled');
  assert(!out.results[0].ok, 'a disabled button reported ok');
  assert(/disabled/.test(out.results[0].error || ''), 'the reason does not mention disabled: ' + JSON.stringify(out.results[0]));
  assert(pay.clicked === 0, 'a disabled button was clicked anyway');
});

check('aria-disabled is treated as disabled', () => {
  const ref = refFor('Send');
  assert(ref, 'no ref for the aria-disabled button');
  const out = run(sandbox, { op: 'act', steps: [{ action: 'click', ref }] });
  assertNoUndefined(out, 'click on aria-disabled');
  assert(!out.results[0].ok, 'an aria-disabled button reported ok');
});

check('a control inside <fieldset disabled> is treated as disabled', () => {
  const out = run(sandbox, { op: 'act', steps: [{ action: 'type', ref: refFor('Inside a disabled fieldset'), text: 'hi' }] });
  assertNoUndefined(out, 'type inside disabled fieldset');
  assert(!out.results[0].ok, 'typing inside a disabled fieldset reported ok');
  assert(/disabled/.test(out.results[0].error || ''), 'the reason does not mention disabled: ' + JSON.stringify(out.results[0]));
});

check('type into a searchbox writes the text', () => {
  const out = run(sandbox, { op: 'act', steps: [{ action: 'type', ref: refFor('Search'), text: 'kira agent' }] });
  assertNoUndefined(out, 'type');
  assert(out.results[0].ok, 'type failed: ' + JSON.stringify(out.results[0]));
  assert(field.value === 'kira agent', 'the field holds "' + field.value + '"');
});

check('type into a link fails instead of pretending', () => {
  const out = run(sandbox, { op: 'act', steps: [{ action: 'type', ref: refFor('Read more'), text: 'x' }] });
  assertNoUndefined(out, 'type into link');
  assert(!out.results[0].ok, 'typing into a link reported ok');
  assert(/cannot type into/.test(out.results[0].error || ''), 'unexpected reason: ' + JSON.stringify(out.results[0]));
});

check('type into a password field is refused', () => {
  const out = run(sandbox, { op: 'act', steps: [{ action: 'type', ref: refFor('Password'), text: 'hunter2' }] });
  assertNoUndefined(out, 'type into password');
  assert(!out.results[0].ok, 'typing into a password field reported ok');
  assert(/password/.test(out.results[0].error || ''), 'unexpected reason: ' + JSON.stringify(out.results[0]));
});

check('select picks the option by value', () => {
  const out = run(sandbox, { op: 'act', steps: [{ action: 'select', ref: refFor('Size'), value: 'l' }] });
  assertNoUndefined(out, 'select');
  assert(out.results[0].ok, 'select failed: ' + JSON.stringify(out.results[0]));
  assert(select.selectedIndex === 1, 'selectedIndex is ' + select.selectedIndex);
});

check('scroll moves the page', () => {
  const before = sandbox.window.scrollY;
  const out = run(sandbox, { op: 'act', steps: [{ action: 'scroll', amount: 2, direction: 'down' }] });
  assertNoUndefined(out, 'scroll');
  assert(out.results[0].ok, 'scroll failed: ' + JSON.stringify(out.results[0]));
  assert(sandbox.window.scrollY > before, 'the page did not move');
});

check('press Enter with submit:false refuses before touching the keys', () => {
  field.focus();
  const out = run(sandbox, { op: 'act', steps: [{ action: 'press', key: 'Enter', submit: false }] });
  assertNoUndefined(out, 'press');
  assert(!out.results[0].ok, 'Enter submitted the form without confirmation');
  assert(/submit/.test(out.results[0].error || ''), 'unexpected reason: ' + JSON.stringify(out.results[0]));
  assert(!form.submitted, 'the form was submitted anyway');
});

check('read returns the page text', () => {
  const out = run(sandbox, { op: 'read', maxChars: 2000 });
  assertNoUndefined(out, 'read');
  assert(/Il testo della pagina/.test(out.text || ''), 'read returned: ' + JSON.stringify(out).slice(0, 200));
});

check('copy uses the internal buffer, never the phone clipboard', () => {
  const start = run(sandbox, { op: 'copyStart' });
  assertNoUndefined(start, 'copyStart');
  assert(start.armed, 'copyStart did not arm');
  const read = run(sandbox, { op: 'copyRead' });
  assert(typeof read.text === 'string', 'copyRead returned ' + JSON.stringify(read));
});

check('an unknown ref is refused with the reason, not a crash', () => {
  const out = run(sandbox, { op: 'act', steps: [{ action: 'click', ref: '9:e0' }] });
  assertNoUndefined(out, 'stale ref');
  assert(!out.results[0].ok, 'a ref from another version reported ok');
  assert(/version|unknown/.test(out.results[0].error || ''), 'unexpected reason: ' + JSON.stringify(out.results[0]));
});

check('a page whose own script throws reports the step and the message', () => {
  go.addEventListener('click', () => {
    throw new Error('the site blew up');
  });
  const out = run(sandbox, { op: 'act', steps: [{ action: 'click', ref: refFor('Find') }] });
  assertNoUndefined(out, 'throwing page');
  assert(!out.results[0].ok, 'a throwing page reported ok');
  assert(/the site blew up/.test(out.results[0].error || ''), 'the page error was swallowed: ' + JSON.stringify(out.results[0]));
  assert(/click/.test(out.results[0].error || ''), 'the failing step is not named: ' + JSON.stringify(out.results[0]));
});

process.stdout.write('\n' + (checks - failures) + '/' + checks + ' checks passed\n');
if (failures) {
  process.stdout.write(failures + ' FAILED\n');
  process.exit(1);
}
