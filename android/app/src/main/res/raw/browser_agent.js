// Motore lato pagina della sessione di navigazione (browser_* tools).
//
// Kotlin lo inietta con evaluateJavascript sostituendo il segnaposto in fondo
// al file con un oggetto JSON. La sostituzione e' testuale e globale, quindi
// il segnaposto deve comparire **una volta sola**: nominarlo qui sopra lo
// farebbe sostituire anche dentro questo commento. Vive nella pagina, quindi
// `window.__jenny` sopravvive fra una chiamata e l'altra ma **muore a ogni
// navigazione**: e' esattamente cio' che rende un riferimento vecchio un errore
// invece di un click sull'elemento sbagliato.
//
// Il tetto sui caratteri si applica **qui**: se il muro di testo attraversa il
// bridge il danno e' gia' fatto — nessuno tronca il risultato di un tool a valle
// (context_governor taglia la cronologia, non la singola risposta).
//
// ---- Cosa e' cambiato l'08/12/2026 (upgrade dei browser tools) --------------
//
// Prima di questo giro il motore indovinava: ruolo e nome con una tabella
// nostra, ref con un contatore che moriva a ogni snapshot, scrittura con
// `el.value = ...` (che React/Vue annullano e che su un contenteditable non fa
// niente), click senza nessun controllo che l'elemento fosse visibile, sbloccato
// e non coperto, e shadow DOM e iframe invisibili.
//
// Adesso:
// - ruolo e nome accessibile vengono da `dom-accessibility-api` (window.__kiraLib,
//   iniettata prima di questo file), con la nostra versione come ripiego;
// - il ref e' un'impronta stabile di ruolo+nome+percorso, non un contatore:
//   guardare la pagina due volte non invalida piu' niente, e un ref vecchio si
//   ritrova per selettore (`@medv/finder`) invece di essere rifiutato;
// - la scrittura passa da `text-field-edit` (execCommand insertText), quindi
//   React/Vue controllati, ProseMirror, Lexical e Quill vedono una modifica vera;
//   poi si **rilegge** il campo, e se ha rifiutato il testo lo si dice;
// - il click passa da un cancello: visibile, sbloccato, non coperto da un altro
//   elemento (elementFromPoint), dentro lo schermo; e lascia delle impronte
//   (url, mutazioni, fuoco) che Python confronta dopo l'attesa per dire se la
//   pagina ha reagito;
// - lo shadow DOM aperto viene attraversato, quindi i componenti Material
//   (Google AI Studio, Gemini) non sono piu' un muro;
// - `settle` e `probe` sono le due domande che Python fa per aspettare:
//   "la pagina e' ferma?" e "questo elemento e' pronto?".
//
// `engine: 'v1'` spegne **tutti** i comportamenti nuovi (librerie, ref stabili,
// scrittura via execCommand, cancello sul click, shadow DOM): e' il ripiego se
// la WebView del telefono si comporta male, e non una seconda copia del vecchio
// codice. Gli iframe non sono coperti: `evaluateJavascript` gira solo nel frame
// principale (deciso l'08/12, fuori da questo giro).
(function (ARGS) {
  var V2 = (ARGS.engine || 'v2') !== 'v1';
  var LIB = window.__kiraLib || null;
  var J = (window.__jenny = window.__jenny || {
    v: 0, n: 0, refs: {}, meta: {}, prev: null, clip: '', clipArmed: false,
    mut: { n: 0, at: 0, obs: null, url: '' }, seq: 0,
  });
  if (!J.mut) J.mut = { n: 0, at: 0, obs: null, url: '' };

  // ---------------------------------------------------------------- visibilità

  // checkVisibility risolve display/visibility/opacity **ereditati**, che è il
  // punto in cui una camminata ingenua sbaglia: getComputedStyle(figlio).display
  // non eredita il `none` di un antenato. Misurato il 29/08 su it.wikipedia.org:
  // senza questo, 2.502 elementi "visibili" di cui la gran parte in sezioni
  // chiuse.
  function visible(el) {
    if (el.getAttribute('aria-hidden') === 'true') return false;
    if (typeof el.checkVisibility === 'function') {
      try {
        if (!el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) return false;
      } catch (e) { /* browser vecchio: si ricade sui controlli sotto */ }
    }
    var r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return false;
    return !clipped(el, r);
  }

  // Il padre vero, anche attraverso uno shadow root: `parentElement` si ferma
  // al bordo della radice, e senza questo un elemento dentro un componente
  // sembrava orfano (e quindi mai ritagliato).
  function parentOf(el) {
    if (el.parentElement) return el.parentElement;
    var root = el.getRootNode ? el.getRootNode() : null;
    return root && root.host ? root.host : null;
  }

  // Il secondo modo di essere invisibili: dentro un contenitore che ritaglia
  // (`overflow:hidden` + altezza a zero). È come Wikipedia mobile chiude le
  // sezioni: i figli hanno un rettangolo valido, ma non si vedono.
  function clipped(el, r) {
    var p = parentOf(el), hops = 0;
    while (p && hops < 6) {
      var s;
      try { s = getComputedStyle(p); } catch (e) { return false; }
      if (s.overflow === 'hidden' || s.overflow === 'clip' ||
          s.overflowY === 'hidden' || s.overflowY === 'clip') {
        var pr = p.getBoundingClientRect();
        if (pr.height <= 1 || pr.width <= 1) return true;
        if (r.bottom <= pr.top + 1 || r.top >= pr.bottom - 1) return true;
      }
      p = parentOf(p); hops++;
    }
    return false;
  }

  // ---------------------------------------------------------------- ruolo/nome

  // Solo ruoli su cui si può agire, più le intestazioni (che orientano) e i
  // landmark (che dividono). Tutto il resto — presentation, none, rowgroup,
  // document — è rumore: misurato il 29/08, arrivava fino a un terzo delle righe.
  var ACTIONABLE = {
    link: 1, button: 1, textbox: 1, searchbox: 1, checkbox: 1, radio: 1,
    combobox: 1, listbox: 1, option: 1, slider: 1, spinbutton: 1, switch: 1,
    tab: 1, menuitem: 1, password: 1,
  };
  var LANDMARK = {
    navigation: 1, main: 1, search: 1, form: 1, banner: 1,
    contentinfo: 1, complementary: 1, region: 1,
  };

  function isPassword(el) {
    return el.tagName.toLowerCase() === 'input' &&
      (el.getAttribute('type') || '').toLowerCase() === 'password';
  }

  function clean(s) {
    return (s || '').replace(/\s+/g, ' ').trim();
  }

  // La nostra tabella, tenuta come ripiego: se `__kiraLib` non c'e' (APK
  // vecchio, script non iniettata, WebView che rifiuta il bundle) il motore
  // continua a funzionare come prima invece di non vedere niente.
  function legacyRole(el) {
    if (isPassword(el)) return 'password';
    var explicit = el.getAttribute('role');
    if (explicit) {
      var first = explicit.split(/\s+/)[0].toLowerCase();
      if (ACTIONABLE[first] || LANDMARK[first] || first === 'heading') return first;
      return null;
    }
    var t = el.tagName.toLowerCase();
    if (t === 'a') return el.hasAttribute('href') ? 'link' : null;
    if (t === 'button') return 'button';
    if (t === 'summary') return 'button';
    if (t === 'input') {
      var ty = (el.getAttribute('type') || 'text').toLowerCase();
      if (ty === 'hidden') return null;
      if (ty === 'checkbox') return 'checkbox';
      if (ty === 'radio') return 'radio';
      if (ty === 'submit' || ty === 'button' || ty === 'reset' || ty === 'image') return 'button';
      if (ty === 'search') return 'searchbox';
      if (ty === 'password') return 'password';
      return 'textbox';
    }
    if (t === 'textarea') return 'textbox';
    if (t === 'select') return 'combobox';
    if (/^h[1-6]$/.test(t)) return 'heading';
    if (t === 'nav') return 'navigation';
    if (t === 'main') return 'main';
    if (t === 'form') return 'form';
    if (t === 'header') return 'banner';
    if (t === 'footer') return 'contentinfo';
    if (t === 'aside') return 'complementary';
    return null;
  }

  function roleOf(el) {
    // Un campo password resta `password` qualunque `role` dichiari la pagina:
    // `<input type=password role=textbox>` passava per un textbox, e il divieto
    // di scriverci non scattava. `dom-accessibility-api` non conosce il tipo
    // `password` (restituisce null), quindi questa riga resta nostra.
    if (isPassword(el)) return 'password';
    // Un contenteditable e' un textbox per la spec ARIA anche senza `role`:
    // la libreria guarda il tag, e un <div contenteditable> le sfugge. È il
    // caso dell'editor di Google AI Studio.
    if (el.isContentEditable && !el.getAttribute('role')) return 'textbox';
    if (V2 && LIB) {
      try {
        var r = LIB.getRole(el);
        if (r) {
          var first = String(r).split(/\s+/)[0].toLowerCase();
          if (ACTIONABLE[first] || LANDMARK[first] || first === 'heading') return first;
          return null;
        }
        return null;
      } catch (e) { /* si ricade sulla nostra tabella */ }
    }
    return legacyRole(el);
  }

  function legacyName(el, r) {
    var n = clean(el.getAttribute('aria-label'));
    if (n) return n;
    var lb = el.getAttribute('aria-labelledby');
    if (lb) {
      var p = document.getElementById(lb.split(/\s+/)[0]);
      if (p) { n = clean(p.innerText || p.textContent); if (n) return n; }
    }
    var id = el.getAttribute('id');
    if (id) {
      try {
        var l = document.querySelector('label[for="' + id.replace(/["\\]/g, '') + '"]');
        if (l) { n = clean(l.innerText || l.textContent); if (n) return n; }
      } catch (e) { /* id non selezionabile: si prosegue */ }
    }
    if (el.closest) {
      var cl = el.closest('label');
      if (cl && cl !== el) { n = clean(cl.innerText || cl.textContent); if (n) return n; }
    }
    n = clean(el.getAttribute('placeholder')); if (n) return n;
    n = clean(el.getAttribute('alt')); if (n) return n;
    n = clean(el.getAttribute('title')); if (n) return n;
    // Il valore è un nome solo per i controlli che non sono segreti.
    if (r !== 'password' && el.value && typeof el.value === 'string') {
      n = clean(el.value); if (n) return n;
    }
    n = clean(el.innerText || el.textContent); if (n) return n;
    // Ripieghi per gli elementi senza testo (icone, immagini linkate): un nome
    // brutto orienta comunque, una riga `link ""` no.
    var img = el.querySelector && el.querySelector('img[alt]');
    if (img) { n = clean(img.getAttribute('alt')); if (n) return n; }
    var href = el.getAttribute && el.getAttribute('href');
    if (href) {
      var tail = href.split('#')[0].split('?')[0].replace(/\/+$/, '').split('/').pop();
      if (tail) return '/' + decodeURIComponent(tail).slice(0, 40);
    }
    return '';
  }

  function nameOf(el, r) {
    if (V2 && LIB) {
      try {
        var n = clean(LIB.computeAccessibleName(el));
        if (n) return n;
      } catch (e) { /* si ricade sotto */ }
    }
    return legacyName(el, r);
  }

  // Il nome del bottone che invia il modulo di *el*, o '' se non c'e' un modulo.
  // Serve alla politica su `press Enter`: un Enter in un campo invia il modulo
  // come un click sul suo bottone, e deve passare dallo stesso lessico dei
  // verbi che costano. Senza bottone, il nome del modulo stesso.
  function formLabel(el) {
    var f = el.form;
    if (!f) return '';
    var btn = f.querySelector(
      'button[type="submit"], button:not([type]), input[type="submit"], input[type="image"]');
    var n = btn ? nameOf(btn, 'button') : '';
    return n || clean(f.getAttribute('aria-label')) || clean(f.getAttribute('name')) || 'form';
  }

  function state(el, r) {
    var bits = [];
    if (el.getAttribute('aria-expanded')) bits.push('expanded=' + el.getAttribute('aria-expanded'));
    if (el.disabled === true || el.getAttribute('aria-disabled') === 'true') bits.push('disabled');
    if (el.readOnly === true || el.getAttribute('aria-readonly') === 'true') bits.push('readonly');
    if (el.required === true || el.getAttribute('aria-required') === 'true') bits.push('required');
    if (el.getAttribute('aria-invalid') === 'true') bits.push('invalid');
    if (r === 'checkbox' || r === 'radio' || r === 'switch') {
      var c = el.checked !== undefined ? el.checked : el.getAttribute('aria-checked') === 'true';
      bits.push(c ? 'checked' : 'unchecked');
    }
    if (el.getAttribute('aria-selected') === 'true') bits.push('selected');
    if (el.getAttribute('aria-pressed') === 'true') bits.push('pressed');
    if (r === 'combobox' && el.options && el.selectedIndex >= 0) {
      var o = el.options[el.selectedIndex];
      if (o) bits.push('value=' + JSON.stringify(clean(o.text).slice(0, 30)));
    }
    if (r === 'textbox' || r === 'searchbox') {
      var v = clean(fieldValue(el));
      if (v) bits.push('value=' + JSON.stringify(v.slice(0, 40)));
    }
    if (r === 'password') bits.push(fieldValue(el) ? 'filled' : 'empty');
    if (r === 'heading') {
      var lv = el.getAttribute('aria-level') || (/^h([1-6])$/.test(el.tagName.toLowerCase())
        ? el.tagName.charAt(1) : '');
      if (lv) bits.push('level=' + lv);
    }
    return bits;
  }

  // Il testo che un campo "contiene", per un input come per un editor ricco.
  function fieldValue(el) {
    var t = el.tagName.toLowerCase();
    if (t === 'input' || t === 'textarea' || t === 'select') return String(el.value == null ? '' : el.value);
    if (el.isContentEditable) return String(el.innerText || el.textContent || '');
    return '';
  }

  // ---------------------------------------------------------------- raccolta

  // Cammina anche dentro gli shadow root **aperti**: i componenti Material
  // (Google AI Studio, Gemini, tanti altri) mettono l'input vero dentro una
  // radice ombra, e `querySelectorAll` non la attraversa. Le radici chiuse
  // restano invisibili, e questo va detto invece che indovinato.
  function collect() {
    var out = [];
    var vh = window.innerHeight || 800;
    var seen = 0;
    var MAX = 4000;
    function walk(root) {
      var all;
      try { all = root.querySelectorAll('*'); } catch (e) { return; }
      for (var i = 0; i < all.length && seen < MAX; i++) {
        var el = all[i];
        seen++;
        var r = roleOf(el);
        if (r) {
          if (visible(el)) {
            var rect = el.getBoundingClientRect();
            var nm = nameOf(el, r);
            if (nm || ACTIONABLE[r]) {
              out.push({
                el: el, role: r, name: nm.slice(0, 80),
                state: state(el, r),
                inView: rect.bottom > 0 && rect.top < vh,
                top: rect.top,
                actionable: !!ACTIONABLE[r],
              });
            }
          }
        }
        if (V2 && el.shadowRoot) walk(el.shadowRoot);
      }
    }
    if (document.body) walk(document.body);
    return out;
  }

  function lineFor(item, ref) {
    var s = '- ' + item.role;
    if (item.name) s += ' "' + item.name + '"';
    var bits = item.state.slice();
    if (ref) bits.unshift('ref=' + ref);
    if (bits.length) s += ' [' + bits.join(' ') + ']';
    return s;
  }

  // L'identita' di un elemento **non comprende il suo ref**: il ref porta il
  // numero di versione, che cambia a ogni snapshot, quindi confrontare le righe
  // gia' composte fa risultare nuova ogni riga di una pagina ferma. Misurato sul
  // telefono il 29/08: "0 invariate, 72 sparite" su due snapshot identici.
  function keyFor(item) {
    return item.role + '|' + item.name + '|' + item.state.join(',');
  }

  // ---------------------------------------------------------------- ref stabili

  // Il percorso strutturale di un elemento, attraverso i confini dello shadow
  // DOM. Serve solo a distinguere due elementi con lo stesso ruolo e lo stesso
  // nome; non finisce mai nel testo dello snapshot.
  function pathKey(el) {
    var parts = [], node = el, hops = 0;
    while (node && hops < 12) {
      var parent = parentOf(node);
      var idx = 0, sib = node;
      while ((sib = sib.previousElementSibling)) idx++;
      parts.push((node.tagName || '#') + idx);
      node = parent; hops++;
    }
    return parts.join('/');
  }

  function hash36(s) {
    var h = 2166136261;
    for (var i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return (h >>> 0).toString(36);
  }

  // L'impronta e' ruolo+nome+percorso: due snapshot della stessa pagina danno lo
  // stesso ref (prima cambiava a ogni snapshot e ogni riferimento in mano al
  // modello moriva guardando la pagina una seconda volta). La versione resta
  // nel ref per riconoscere un documento diverso.
  function idFor(el, role, name, version) {
    var base = 'e' + hash36(role + '|' + name + '|' + pathKey(el));
    var ref = version + ':' + base;
    var n = 2;
    while (J.refs[ref] && J.refs[ref] !== el) {
      ref = version + ':' + base + '-' + (n++);
    }
    return ref;
  }

  // ---------------------------------------------------------------- snapshot

  function snapshot(args) {
    var maxChars = args.maxChars || 2000;
    var filter = clean(args.filter).toLowerCase();
    var version = args.version;
    // La versione e' quella del **documento**, non della fotografia. Guardare
    // una pagina non la cambia: azzerare i ref a ogni snapshot faceva morire
    // riferimenti ancora buoni, e il modello si ritrovava rifiutato per aver
    // guardato due volte. Misurato il 29/08 su it.m.wikipedia.org: uno snapshot
    // di troppo e il browser_read successivo veniva respinto.
    // La protezione resta: un elemento sostituito sotto non e' piu' connesso al
    // documento, e resolve() lo rifiuta lo stesso.
    if (J.v !== version) { J.v = version; J.refs = {}; J.meta = {}; J.prev = null; J.n = 0; }

    var items = collect();
    var n = 0;
    var lines = [];
    var keys = [];
    var index = {};
    var used = 0;
    var deferred = {};      // ruolo -> quante righe non mostrate
    var truncated = false;

    function push(item) {
      // Il ref si assegna **dopo** il tetto: allocarlo prima lascia buchi nella
      // numerazione e mette nella mappa elementi che il modello non ha mai visto.
      var probeLine = lineFor(item, item.actionable ? idFor(item.el, item.role, item.name, version) : null);
      if (used + probeLine.length + 1 > maxChars) { truncated = true; return false; }
      var ref = null;
      if (item.actionable) {
        ref = idFor(item.el, item.role, item.name, version);
        n++;
        J.refs[ref] = item.el;
        var rect = item.el.getBoundingClientRect();
        J.meta[ref] = {
          role: item.role, name: item.name,
          selector: V2 ? selectorFor(item.el) : '',
          rect: [Math.round(rect.left), Math.round(rect.top), Math.round(rect.width), Math.round(rect.height)],
        };
        // Ruolo e nome tornano anche a parte, non solo dentro il testo: la
        // politica su cosa si puo' cliccare e dove si puo' scrivere sta in
        // Python, dove si puo' testare, ma il nome accessibile lo sa solo la
        // pagina. Questo indice non arriva al modello.
        index[ref] = [item.role, item.name, formLabel(item.el)];
      }
      lines.push(lineFor(item, ref)); keys.push(keyFor(item));
      used += probeLine.length + 1;
      return true;
    }

    // Con un filtro si cerca: contano gli elementi che portano quel testo, ovunque
    // siano. Senza, si guarda: conta quel che si vede adesso, e il resto si conta
    // invece di elencarlo (e' cio' che tiene una pagina vera dentro il tetto).
    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      // Il filtro guarda il nome **e** il ruolo: chiedere filter="heading" e
      // ricevere le intestazioni e' quello che chiunque si aspetta, e senza
      // questo il modello ci prova comunque e trova il vuoto.
      var wanted = filter
        ? (it.name.toLowerCase().indexOf(filter) >= 0 || it.role === filter)
        : it.inView;
      if (!wanted) { deferred[it.role] = (deferred[it.role] || 0) + 1; continue; }
      if (!push(it)) { deferred[it.role] = (deferred[it.role] || 0) + 1; }
    }

    // Il resto si conta, non si elenca. Elencarlo è quello che porta una pagina
    // vera a decine di migliaia di caratteri (misurato: 102.510 su Wikipedia).
    var rest = [];
    for (var k in deferred) if (deferred[k]) rest.push(deferred[k] + ' ' + k);
    var trailer = '';
    if (rest.length) {
      trailer = (filter ? '… without "' + filter + '" in the name: ' : '… off screen: ') +
        rest.sort().join(', ') +
        (filter ? '.' : ' — use filter="<text>" to reach them, or scroll.');
    }
    if (truncated) {
      trailer = (trailer ? trailer + '\n' : '') +
        '… snapshot truncated at ' + maxChars + ' characters.';
    }

    var text = lines.join('\n') + (trailer ? '\n' + trailer : '');

    // Modalità differenza: si mandano solo le righe nuove. Dopo una navigazione
    // J.prev non c'è (documento nuovo) e si ricade sul pieno, che è corretto.
    // Una ricerca non entra nel confronto in nessuna delle due direzioni: né come
    // termine di paragone (v. sotto), né come cosa da confrontare. Misurato sul
    // telefono: uno snapshot filtrato contro la fotografia intera precedente
    // dichiarava "20 sparite", che erano semplicemente le righe non richieste.
    var diff = null;
    if (args.mode === 'diff' && J.prev && !filter) {
      var before = {};
      for (var b = 0; b < J.prev.length; b++) before[J.prev[b]] = 1;
      var added = [];
      for (var c = 0; c < lines.length; c++) if (!before[keys[c]]) added.push(lines[c]);
      var kept = lines.length - added.length;
      var removed = J.prev.length - kept;
      diff = (added.length ? added.join('\n') : '(nothing new on the page)') +
        '\n… ' + kept + ' unchanged, ' + removed + ' gone.' +
        (trailer ? '\n' + trailer : '');
    }
    // Una fotografia filtrata e' una ricerca, non un ritratto della pagina:
    // tenerla come termine di paragone fa dire alla differenza successiva che
    // sono "sparite" tutte le righe che il filtro non aveva chiesto.
    if (!filter) J.prev = keys;

    return {
      url: location.href,
      title: clean(document.title).slice(0, 100),
      version: version,
      refs: n,
      total: items.length,
      chars: text.length,
      index: index,
      text: diff !== null ? diff : text,
      mode: diff !== null ? 'diff' : 'full',
    };
  }

  // Un selettore CSS che ritrova l'elemento, o '' se non si puo' calcolare.
  // Serve solo al riparo di un ref invecchiato, quindi un fallimento qui non e'
  // un errore: si torna a ruolo+nome.
  function selectorFor(el) {
    if (!V2 || !LIB || !LIB.finder) return '';
    try {
      return LIB.finder(el, { timeoutMs: 40 });
    } catch (e) {
      return '';
    }
  }

  // ---------------------------------------------------------------- riparo

  function resolve(ref) {
    if (!ref) return { error: 'missing ref' };
    var v = String(ref).split(':')[0];
    var el = J.refs[ref];
    if (String(J.v) !== v) {
      // Un ref di un documento precedente non si indovina. Ma se l'elemento e'
      // ancora li', stesso ruolo e stesso nome, ritrovarlo e' meglio che
      // chiedere al modello un altro snapshot: il riparo si dice (`repaired`),
      // non si nasconde.
      var repaired = repair(ref);
      if (repaired) return { el: repaired, repaired: true };
      return { error: 'ref "' + ref + '" is from version ' + v + ', the current snapshot is ' +
        J.v + ' — the page has changed, run browser_snapshot again' };
    }
    if (!el) return { error: 'ref "' + ref + '" is unknown in this snapshot' };
    if (!el.isConnected) {
      var again = repair(ref);
      if (again) return { el: again, repaired: true };
      return { error: 'ref "' + ref + '" is no longer in the document — run browser_snapshot again' };
    }
    return { el: el };
  }

  function repair(ref) {
    var meta = J.meta[ref];
    if (!meta || !V2) return null;
    var found = null;
    if (meta.selector) {
      try {
        var bySelector = document.querySelector(meta.selector);
        if (bySelector && roleOf(bySelector) === meta.role) found = bySelector;
      } catch (e) { /* selettore non piu' valido */ }
    }
    if (!found && meta.role && meta.name) {
      var items = collect();
      for (var i = 0; i < items.length; i++) {
        if (items[i].role === meta.role && items[i].name === meta.name) { found = items[i].el; break; }
      }
    }
    if (!found) return null;
    // Il ref riparato torna nella mappa sotto il nome nuovo, cosi' il prossimo
    // passo non paga un'altra ricerca.
    J.refs[ref] = found;
    return found;
  }

  // ---------------------------------------------------------------- attesa

  // Un osservatore solo, installato alla prima domanda: conta le mutazioni e
  // ricorda quando e' successa l'ultima. `settle` legge quei due numeri, e la
  // risposta e' "la pagina e' ferma da N ms?" — l'attesa vera la fa Python, che
  // puo' dormire; qui non si puo' aspettare senza bloccare la WebView.
  function ensureObserver() {
    if (J.mut.obs || typeof MutationObserver !== 'function') return;
    try {
      J.mut.obs = new MutationObserver(function (records) {
        J.mut.n += records.length;
        J.mut.at = Date.now();
      });
      J.mut.obs.observe(document.documentElement || document.body, {
        subtree: true, childList: true, attributes: true, characterData: true,
      });
    } catch (e) { J.mut.obs = null; }
  }

  function marks() {
    ensureObserver();
    var active = document.activeElement;
    return {
      url: String(location.href),
      muts: J.mut.n,
      focus: active ? (roleOf(active) || active.tagName.toLowerCase()) : '',
      focusName: active ? nameOf(active, roleOf(active) || '') : '',
    };
  }

  function settle() {
    ensureObserver();
    var now = Date.now();
    var quiet = J.mut.at ? now - J.mut.at : 100000;
    return {
      quietMs: quiet,
      muts: J.mut.n,
      url: String(location.href),
      title: clean(document.title).slice(0, 100),
      readyState: document.readyState,
      focus: document.activeElement ? (roleOf(document.activeElement) || document.activeElement.tagName.toLowerCase()) : '',
    };
  }

  // "Questo elemento e' pronto?" — la domanda dell'attesa per idratazione: un
  // bottone che nasce disabilitato e si sblocca quando il framework ha finito.
  function probe(args) {
    var res = args.ref ? resolve(args.ref) : null;
    var el = res && res.el ? res.el : null;
    if (!el && (args.role || args.name)) {
      var items = collect();
      var want = clean(args.name).toLowerCase();
      for (var i = 0; i < items.length; i++) {
        var it = items[i];
        if (args.role && it.role !== args.role) continue;
        if (want && it.name.toLowerCase().indexOf(want) < 0) continue;
        el = it.el; break;
      }
    }
    if (!el) return { found: false, ready: false, why: 'not on the page yet' };
    var why = blockingReason(el);
    return {
      found: true,
      ready: !why,
      why: why || '',
      value: fieldValue(el).slice(0, 80),
      rect: (function () { var r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })(),
    };
  }

  // ---------------------------------------------------------------- immagini

  // Le immagini che la pagina mostra, con **la variante piu' grande** che il
  // suo `srcset` offre. Serve a `save_image`: senza, il modello sa che c'e'
  // un'immagine ma non che indirizzo ha, e su una pagina con `srcset`
  // l'indirizzo "normale" e' la miniatura. Le icone e i pixel di tracciamento
  // (sotto i 24 px) non sono immagini per chi guarda.
  function absolute(u) {
    try { return new URL(u, location.href).href; } catch (e) { return u || ''; }
  }

  function biggest(img) {
    var best = absolute(img.currentSrc || img.src || '');
    var bestW = img.naturalWidth || 0;
    var set = img.getAttribute('srcset') || '';
    if (!set) return best;
    var parts = set.split(',');
    for (var i = 0; i < parts.length; i++) {
      var bits = parts[i].replace(/^\s+|\s+$/g, '').split(/\s+/);
      var u = bits[0];
      if (!u || u.indexOf('data:') === 0) continue;
      var w = bits.length > 1 && bits[1].indexOf('w') > 0 ? parseInt(bits[1], 10) : 0;
      if (w > bestW) { bestW = w; best = absolute(u); }
    }
    return best;
  }

  function images() {
    var out = [];
    var list = document.images || [];
    for (var i = 0; i < list.length && out.length < 40; i++) {
      var img = list[i];
      var r = img.getBoundingClientRect();
      if (r.width < 24 || r.height < 24) continue;
      var url = biggest(img);
      if (!url) continue;
      out.push({
        n: out.length + 1,
        url: url,
        w: Math.round(img.naturalWidth || r.width),
        h: Math.round(img.naturalHeight || r.height),
        alt: clean(img.alt || img.title || '').slice(0, 80),
      });
    }
    return out;
  }

  // ---------------------------------------------------------------- azioni

  function fire(el, type, init) {
    try {
      var ev;
      if (type === 'input' && typeof InputEvent === 'function') {
        ev = new InputEvent('input', { bubbles: true, cancelable: false, inputType: (init && init.inputType) || 'insertText', data: init && init.data });
      } else {
        ev = new Event(type, { bubbles: true });
      }
      el.dispatchEvent(ev);
    } catch (e) { /* un evento che la pagina rifiuta non ferma il passo */ }
  }

  // Perche' questo elemento non si puo' usare adesso, in una frase che dice
  // cosa fare. Vuoto = si puo'. Il 07/12 il click rispondeva "ok" anche quando
  // cadeva su un banner sopra il bottone.
  function blockingReason(el) {
    if (!el.isConnected) return 'it is no longer on the page';
    if (el.disabled === true) return 'it is disabled';
    if ((el.getAttribute('aria-disabled') || '').toLowerCase() === 'true') return 'it is disabled (aria-disabled)';
    var fs = el.closest ? el.closest('fieldset[disabled]') : null;
    if (fs && fs !== el) return 'it is inside a disabled fieldset';
    if (!visible(el)) return 'it is not visible (hidden, collapsed or zero-sized)';
    var r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return 'it has no size on screen';
    var cx = Math.min(Math.max(r.left + r.width / 2, 0), (window.innerWidth || 360) - 1);
    var cy = Math.min(Math.max(r.top + r.height / 2, 0), (window.innerHeight || 800) - 1);
    var hit = null;
    try { hit = document.elementFromPoint(cx, cy); } catch (e) { hit = null; }
    if (hit && hit !== el && !el.contains(hit) && !(hit.shadowRoot && hit.shadowRoot.contains(el))) {
      var cover = roleOf(hit) || hit.tagName.toLowerCase();
      var coverName = nameOf(hit, cover).slice(0, 40);
      return 'something else is on top of it (' + cover + (coverName ? ' "' + coverName + '"' : '') + ')';
    }
    return '';
  }

  // Scrittura. `el.value = text` non basta: React e Vue controllati rimettono il
  // valore al render successivo, e un contenteditable non ha nemmeno `value`.
  // `text-field-edit` scrive con `execCommand('insertText')`, che produce un
  // `beforeinput`/`input` vero: e' quello che vedono ProseMirror, Lexical, Quill
  // e gli input controllati. Poi si rilegge il campo: se ha rifiutato il testo,
  // il passo fallisce dicendo cosa contiene adesso.
  function nativeSet(el, text) {
    var tag = el.tagName.toLowerCase();
    var proto = tag === 'textarea' ? window.HTMLTextAreaElement && HTMLTextAreaElement.prototype
      : window.HTMLInputElement && HTMLInputElement.prototype;
    var desc = proto ? Object.getOwnPropertyDescriptor(proto, 'value') : null;
    if (desc && desc.set) desc.set.call(el, text); else el.value = text;
    fire(el, 'input', { inputType: 'insertText', data: text });
    fire(el, 'change');
  }

  function typeInto(el, text) {
    var tag = el.tagName.toLowerCase();
    var editable = el.isContentEditable === true;
    if (isPassword(el)) return { error: 'I don\'t type into a password field: the user enters credentials.' };
    if (tag !== 'input' && tag !== 'textarea' && !editable) {
      var r0 = roleOf(el) || tag;
      return { error: 'cannot type into this: ' + r0 + ' "' + nameOf(el, r0).slice(0, 40) +
        '". It takes a textbox, a searchbox or a rich editor: look for one in the snapshot, ' +
        'or click this first if it opens a field.' };
    }
    if (el.readOnly === true || el.getAttribute('aria-readonly') === 'true') {
      return { error: 'the field is read-only' };
    }
    try { el.scrollIntoView({ block: 'center' }); } catch (e) { /* niente scroll */ }
    try { el.focus(); } catch (e) { /* fuoco rifiutato */ }
    var before = fieldValue(el);
    var used = '';
    if (V2 && LIB && LIB.setFieldText) {
      try { LIB.setFieldText(el, text); used = 'insertText'; } catch (e) { used = ''; }
    }
    var after = fieldValue(el);
    if (normalize(after) !== normalize(text) && (tag === 'input' || tag === 'textarea')) {
      // Seconda strada: il setter nativo della proprieta' + un input vero. Serve
      // quando execCommand e' disabilitato o il campo e' dentro uno shadow root
      // che rifiuta la selezione.
      nativeSet(el, text);
      used = used ? used + '+native' : 'native';
      after = fieldValue(el);
    }
    if (normalize(after) !== normalize(text)) {
      return {
        error: 'the field did not keep the text: it holds "' + clean(after).slice(0, 60) + '"' +
          (before ? ' (it had "' + clean(before).slice(0, 40) + '" before)' : '') +
          '. The page rewrites it — try clicking the field first, or typing into the editor itself.',
      };
    }
    return { ok: true, value: clean(after).slice(0, 60), how: used || 'unchanged' };
  }

  function normalize(s) {
    return String(s == null ? '' : s).replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  }

  function act(args) {
    var steps = args.steps || [];
    var results = [];
    var navHint = false;
    for (var i = 0; i < steps.length; i++) {
      var st = steps[i];
      var a = (st.action || '').toLowerCase();
      var r = { i: i, action: a, ok: false };
      try {
        if (a === 'wait') {
          // L'attesa vera la fa Python con `settle`/`probe`: qui il passo dice
          // solo "aspetta", e non blocca la WebView.
          r.ok = true;
        } else if (a === 'scroll') {
          // `amount` sono schermate, non pixel. Il modello passa numeri da pixel
          // (visti 300, 1500, 2500), che senza tetto mandano la pagina a fondo
          // corsa e costano tre chiamate per tornare indietro.
          var screens = Math.max(1, Math.min(10, st.amount || 1));
          var amount = screens * (window.innerHeight || 800) * 0.85;
          if ((st.direction || 'down') === 'up') amount = -amount;
          window.scrollBy(0, amount);
          r.ok = true; r.scrollY = window.scrollY;
        } else if (a === 'press') {
          var target = document.activeElement || document.body;
          var key = st.key || 'Enter';
          // `submit: false` lo mette Python quando non sa (o non deve) far
          // partire il modulo: l'invio si fa allora col click sul bottone, che
          // passa dal controllo sui verbi che costano. Il rifiuto viene **prima**
          // dei tasti: un keydown Enter lo legge anche il JavaScript della
          // pagina, e un gestore che paga all'Enter non aspetta il submit.
          if (key === 'Enter' && target.form && st.submit === false) {
            r.error = 'Enter would submit the form "' + formLabel(target) + '": click its ' +
              'button instead, or repeat the step with "confirm": true if the user said yes.';
            results.push(r); break;
          }
          ['keydown', 'keyup'].forEach(function (t) {
            target.dispatchEvent(new KeyboardEvent(t, { key: key, bubbles: true }));
          });
          if (key === 'Enter' && target.form) {
            target.form.requestSubmit ?
              target.form.requestSubmit() : target.form.submit(); navHint = true;
          }
          r.ok = true;
        } else {
          var res = resolve(st.ref);
          if (res.error) { r.error = res.error; results.push(r); break; }
          var el = res.el;
          if (res.repaired) r.repaired = true;
          if (a === 'click' || a === 'type' || a === 'select') {
            // Il cancello: si prova comunque, ma se l'elemento e' coperto o
            // spento lo si dice **prima**, con la ragione, invece di rispondere
            // "ok" a un click che non e' arrivato a destinazione.
            var why = blockingReason(el);
            // Il velo si tratta come fa la strada DevTools: si tocca cio' che sta
            // sopra (un backdrop si chiude cosi'), si rimette il controllo e,
            // se non basta, Esc. Del tocco vero questa strada non e' capace:
            // `click()` da script e' un evento non fidato, ed e' l'unica cosa
            // che qui manca rispetto a DevTools.
            if (why && why.indexOf('something else is on top of it') === 0 && a === 'click') {
              var rr = el.getBoundingClientRect();
              var covering = null;
              try {
                covering = document.elementFromPoint(
                  Math.min(Math.max(rr.left + rr.width / 2, 0), (window.innerWidth || 360) - 1),
                  Math.min(Math.max(rr.top + rr.height / 2, 0), (window.innerHeight || 800) - 1));
              } catch (e) { covering = null; }
              if (covering && covering !== el) {
                var coverRole = roleOf(covering) || covering.tagName.toLowerCase();
                try { covering.click(); } catch (e) { /* il velo non risponde */ }
                var again = blockingReason(el);
                if (again) {
                  try {
                    ['keydown', 'keyup'].forEach(function (t) {
                      document.dispatchEvent(new KeyboardEvent(t, { key: 'Escape', keyCode: 27, bubbles: true }));
                    });
                  } catch (e) { /* niente Esc */ }
                  again = blockingReason(el);
                }
                if (!again) {
                  why = '';
                  r.closed = coverRole;
                } else {
                  why = again + ' (closing it did not bring the control back yet: take a fresh ' +
                    'snapshot, the overlay may still be animating or wants a choice)';
                }
              }
            }
            if (why) {
              r.error = 'cannot ' + a + ' this element: ' + why +
                '. Take a fresh snapshot and look for what is covering it, or close the overlay first.';
              results.push(r); break;
            }
          }
          if (a === 'click') {
            try { el.scrollIntoView({ block: 'center' }); } catch (e) { /* niente scroll */ }
            if (el.tagName === 'A' && el.getAttribute('href')) navHint = true;
            if (el.type === 'submit' || el.tagName === 'BUTTON') navHint = true;
            // Le impronte si prendono **prima**: Python le confronta con `settle`
            // per dire se la pagina ha reagito, invece di sperare.
            r.marks = marks();
            el.click();
            r.ok = true;
          } else if (a === 'type') {
            var typed = typeInto(el, st.text == null ? '' : String(st.text));
            if (typed.error) { r.error = typed.error; results.push(r); break; }
            r.ok = true; r.value = typed.value; r.how = typed.how;
          } else if (a === 'select') {
            var tag = el.tagName.toLowerCase();
            if (tag !== 'select') {
              r.error = 'not a dropdown: ' + (roleOf(el) || tag) +
                '. For a custom listbox, click it and then click the option in the next snapshot.';
              results.push(r); break;
            }
            var want = String(st.value == null ? '' : st.value).toLowerCase();
            var picked = -1;
            for (var o = 0; o < (el.options || []).length; o++) {
              var opt = el.options[o];
              if (String(opt.value).toLowerCase() === want ||
                  clean(opt.text).toLowerCase() === want) { picked = o; break; }
            }
            if (picked < 0) {
              r.error = 'no option "' + st.value + '" in this list';
              results.push(r); break;
            }
            el.selectedIndex = picked;
            fire(el, 'input'); fire(el, 'change');
            r.ok = true; r.selected = clean(el.options[picked].text);
          } else {
            r.error = 'unknown action: ' + a;
            results.push(r); break;
          }
        }
      } catch (e) {
        // Il messaggio vero, con il passo che l'ha prodotto: "isDisabled is not
        // defined" da solo non diceva ne' dove ne' cosa. Il 07/12 l'utente ha
        // letto «خطأ تقني» perche' il dettaglio non arrivava fino a lui.
        var why2 = String(e && e.message ? e.message : e);
        r.error = 'the page script failed on this step (' + a + '): ' + why2;
        results.push(r); break;
      }
      results.push(r);
    }
    var failed = results.length && !results[results.length - 1].ok;
    return { results: results, failed: failed, navHint: navHint, done: results.length };
  }

  // ---------------------------------------------------------------- lettura

  // Il testo di una regione. ``innerText`` salta cio' che non si vede, e i
  // siti da telefono chiudono le sezioni a fisarmonica: sulla Wikipedia mobile
  // di un articolo restavano l'introduzione e i titoli (1.014 caratteri,
  // misurato sul telefono). Quando il testo nascosto e' molto piu' del
  // visibile si legge anche quello, da una copia senza script, stili, menu e
  // moduli; altrimenti vale il visibile, che non porta con se' il testo dei
  // banner chiusi.
  var NOT_PROSE = 'script,style,noscript,template,svg,nav,aside,header,footer,form,button,' +
    'select,[aria-hidden="true"],[role="navigation"],[role="dialog"]';

  function readableText(el) {
    var vis = clean(el.innerText || '');
    var copy = el.cloneNode(true);
    var junk = copy.querySelectorAll(NOT_PROSE);
    for (var i = 0; i < junk.length; i++) {
      if (junk[i].parentNode) junk[i].parentNode.removeChild(junk[i]);
    }
    var all = clean(copy.textContent || '');
    return all.length > vis.length * 2 ? all : (vis || all);
  }

  function read(args) {
    var maxChars = args.maxChars || 4000;
    var el = document.body;
    if (args.ref) {
      var res = resolve(args.ref);
      if (res.error) return { error: res.error };
      el = res.el;
    } else {
      var main = document.querySelector('main, [role="main"], article');
      if (main) el = main;
    }
    var txt = readableText(el);
    return {
      url: location.href,
      chars: txt.length,
      truncated: txt.length > maxChars,
      text: txt.slice(0, maxChars),
    };
  }

  // ---------------------------------------------------------------- copia

  // Buffer di copia interno: il sito "copia", noi catturiamo, la clipboard
  // del telefono non viene mai toccata.
  function copyStart() {
    J.clip = '';
    if (!J.clipArmed) {
      J.clipArmed = true;
      document.addEventListener('copy', function (e) {
        try {
          var t = String(document.getSelection() || '');
          if (t) { J.clip = t; if (e.preventDefault) e.preventDefault(); }
        } catch (err) { /* la selezione non era leggibile */ }
      }, true);
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText = function (t) { J.clip = String(t); return Promise.resolve(); };
        }
      } catch (err) { /* clipboard non patchabile: resta l'evento copy */ }
    }
    return { armed: true };
  }

  function copyRead() { return { text: J.clip || '' }; }

  // ---------------------------------------------------------------- dispatch

  try {
    if (ARGS.op === 'snapshot') return JSON.stringify(snapshot(ARGS));
    if (ARGS.op === 'copyStart') return JSON.stringify(copyStart());
    if (ARGS.op === 'copyRead') return JSON.stringify(copyRead());
    if (ARGS.op === 'act') return JSON.stringify(act(ARGS));
    if (ARGS.op === 'read') return JSON.stringify(read(ARGS));
    if (ARGS.op === 'settle') return JSON.stringify(settle());
    if (ARGS.op === 'probe') return JSON.stringify(probe(ARGS));
    if (ARGS.op === 'images') return JSON.stringify({ url: absolute(location.href), images: images() });
    return JSON.stringify({ error: 'unknown op: ' + ARGS.op });
  } catch (e) {
    return JSON.stringify({ error: 'the page script failed: ' + String(e && e.message ? e.message : e) });
  }
})(__ARGS__);
