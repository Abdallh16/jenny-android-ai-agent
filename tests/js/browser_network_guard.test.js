// La guardia di rete di Kira (`res/raw/browser_network_guard.js`) eseguita
// davvero.
//
// Stessa ragione del banco del motore di pagina: quel file viene iniettato in
// ogni frame prima degli script della pagina, e nessuno lo eseguiva. Un
// identificatore che non esiste qui non produce una frase sul telefono: produce
// una pagina che parla con la rete di casa. Qui la guardia gira contro un
// `window` finto con un WebSocket finto, e le tre domande che conta — blocco
// degli indirizzi privati, passaggio degli indirizzi pubblici, WebRTC spento —
// hanno una risposta verificabile.
//
// Nessuna dipendenza: `node tests/js/browser_network_guard.test.js`.

'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SCRIPT = path.join(__dirname, '..', '..', 'android', 'app', 'src', 'main', 'res', 'raw', 'browser_network_guard.js');
const SOURCE = fs.readFileSync(SCRIPT, 'utf8');

class FakeSocket {
  constructor(url) {
    this.url = url;
    this.readyState = FakeSocket.OPEN;
  }
}
FakeSocket.CONNECTING = 0;
FakeSocket.OPEN = 1;
FakeSocket.CLOSING = 2;
FakeSocket.CLOSED = 3;

// Il verdetto del nativo: privato = bloccato, pubblico = no. È la stessa
// domanda che fa `JennyBrowserGuard.blocked` sul telefono.
function isPrivate(host) {
  return host === 'localhost' || /^127\./.test(host) || /^192\.168\./.test(host) ||
    /^10\./.test(host) || /^169\.254\./.test(host) || host === '::1';
}

function makeWindow(blocked) {
  const window = {
    WebSocket: FakeSocket,
    RTCPeerConnection: class FakePeerConnection {},
    location: { href: 'https://example.test/' },
  };
  if (blocked !== null) {
    window.JennyBrowserGuard = { blocked };
  }
  return window;
}

function run(blocked) {
  const window = makeWindow(blocked);
  const sandbox = {
    window,
    location: window.location,
    URL,
    DOMException,
    Reflect,
    Object,
    String,
    TypeError,
    console,
  };
  vm.runInNewContext(SOURCE, sandbox, { timeout: 5000 });
  return window;
}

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

function refusedBy(fn) {
  try {
    fn();
  } catch (err) {
    return err;
  }
  return null;
}

check('a private address is refused before connecting', () => {
  const window = run(isPrivate);
  const err = refusedBy(() => new window.WebSocket('ws://192.168.1.1/socket'));
  assert(err, 'a socket to 192.168.1.1 was allowed');
  assert(/private or local address/.test(err.message), 'unexpected refusal: ' + err.message);
  assert(err.name === 'SecurityError', 'refused with ' + err.name);
});

check('localhost and loopback are refused too', () => {
  const window = run(isPrivate);
  for (const url of ['ws://localhost:8080/', 'ws://127.0.0.1/', 'ws://[::1]/']) {
    const err = refusedBy(() => new window.WebSocket(url));
    assert(err, url + ' was allowed');
  }
});

check('a public address still connects', () => {
  const window = run(isPrivate);
  const socket = new window.WebSocket('wss://example.com/socket');
  assert(socket.url === 'wss://example.com/socket', 'the socket did not get the url');
});

check('without the native verdict everything is refused', () => {
  const window = run(null);
  const err = refusedBy(() => new window.WebSocket('wss://example.com/socket'));
  assert(err, 'a socket was allowed with no native guard to ask');
});

check('the guarded constructor keeps the constants and instanceof', () => {
  const window = run(isPrivate);
  assert(window.WebSocket.OPEN === FakeSocket.OPEN, 'WebSocket.OPEN was lost');
  const socket = new window.WebSocket('wss://example.com/');
  assert(socket instanceof FakeSocket, 'the guarded socket is not an instance of the native one');
});

check('calling WebSocket without new is still an error', () => {
  const window = run(isPrivate);
  const err = refusedBy(() => window.WebSocket('wss://example.com/'));
  assert(err, 'WebSocket() without new did not throw');
});

check('WebRTC cannot be constructed at all', () => {
  const window = run(isPrivate);
  const err = refusedBy(() => new window.RTCPeerConnection());
  assert(err, 'RTCPeerConnection was constructible');
  assert(/disabled in this browser/.test(err.message), 'unexpected refusal: ' + err.message);
});

process.stdout.write('\n' + (checks - failures) + '/' + checks + ' checks passed\n');
if (failures) {
  process.stdout.write(failures + ' FAILED\n');
  process.exit(1);
}
