"""Quando Kira puo' dormire, e quando no.

Il gateway vive in un foreground service che oggi non scende mai: acceso dal
boot, resta su con la sua notifica anche quando non c'e' niente da fare, e con
lui restano su Python e la WebView. Su un telefono debole (J6, Android 10)
questo e' il grosso del consumo a schermo spento.

Questo modulo risponde a **una** domanda, e la risponde in un posto solo:
*adesso si puo' spegnere?* Chi decide e' :func:`decide`; chi la chiama e' il
gateway (per la notifica) e il service Kotlin (per scendere). La regola e'
deliberatamente conservativa: nel dubbio si resta su. Un processo che dorme
quando non doveva perde un turno o un promemoria, e costa piu' di un'ora di
batteria.

Cosa conta come "lavoro in corso":

- un turno in scrittura su una sessione (``AgentLoop.busy_session_keys``);
- un aiutante vivo (``SubagentManager.live_helper_states``);
- una chiamata al browser in corso, o appena finita (v.
  :data:`BROWSER_ACTIVE_WINDOW_S`): la WebView sta guidando qualcosa.
  Una sessione **aperta e ferma** non e' lavoro: la WebView costa memoria, ma
  tenerla su vuol dire tenere su tutto il processo, e la notifica con lui. La
  sessione si riapre quando serve, e chiuderla non perde niente che non sia
  una pagina da ricaricare;
- un messaggio in ingresso gia' in coda (``MessageBus.inbound``);
- un job del cron in esecuzione adesso.

Cosa conta come "lavoro futuro": la prossima scadenza del cron. Le sveglie
esatte sono gia' armate da Python per quella scadenza (``power.schedule_wake``),
quindi qui serve solo il numero, non un'altra sveglia.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any

# Quanto prima di una scadenza vale la pena restare svegli invece di spegnersi
# e riaccendersi: un job fra tre minuti non giustifica un ciclo di spegnimento
# e riavvio del runtime.
DEFAULT_GRACE_MS = 5 * 60 * 1000

# Quanto una sessione di browser resta "al lavoro" dopo l'ultima chiamata.
# Il lucchetto dice "c'e' una chiamata in volo"; questa finestra copre il
# secondo caso che il lucchetto non vede — una pagina appena aperta che sta
# ancora caricando — e scade da sola. Trenta secondi: il tempo di un caricamento
# lento, non di una pausa caffe'.
BROWSER_ACTIVE_WINDOW_S = 30.0


@dataclass(frozen=True)
class IdleReport:
    """Fotografia di quel che il gateway sta facendo in questo istante.

    ``code`` e' la stessa cosa di ``reason`` in forma traducibile: la riga di
    stato in Impostazioni la mostra all'utente, e il testo qui sotto e' in
    italiano per il log, non per lo schermo (``settings.gateway.reason.<code>``
    in ``en``/``ar``/``it``).
    """

    running: bool
    pending_inbound: int
    next_due_ms: int | None
    reason: str
    code: str = "unknown"

    def as_dict(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "pendingInbound": self.pending_inbound,
            "nextDueMs": self.next_due_ms,
            "reason": self.reason,
            "code": self.code,
        }


@dataclass(frozen=True)
class Decision:
    """Cosa fare adesso: dormire, o restare su e perche'."""

    sleep: bool
    reason: str


def _call(obj: Any, name: str, default: Any) -> Any:
    """Legge un metodo o un attributo senza far fallire il chiamante.

    Ogni sonda qui e' "di contorno": il gateway deve poter decidere anche se un
    pezzo del grafo non c'e' (onboarding non finito, agente mai creato, canali
    spenti). Un'eccezione qui non deve ne' svegliare ne' addormentare per
    sbaglio — il valore di ripiego lo sceglie chi chiama, ed e' sempre quello
    prudente.
    """
    value = getattr(obj, name, None)
    if value is None:
        return default
    try:
        return value() if callable(value) else value
    except Exception:
        return default


def _busy_sessions(agent: Any) -> tuple[str, ...]:
    keys = _call(agent, "busy_session_keys", ())
    return tuple(keys or ())


def _attr(obj: Any, name: str, default: Any) -> Any:
    """Come :func:`_call`, ma per un attributo: una property che solleva non
    deve far cadere la misura."""
    try:
        return getattr(obj, name, default)
    except Exception:
        return default


def _live_helpers(agent: Any) -> int:
    """Gli aiutanti che stanno lavorando **adesso**, non quelli che esistono.

    ``live_helper_states`` elenca i tentativi vivi con il loro stato, e lo
    stato puo' essere ``stalled``: un aiutante piantato — un ``app-builder``
    che non produce piu' niente (08/12/2026) — non sta facendo nulla, e
    contarlo teneva su per sempre la notifica "sta lavorando" e il processo
    con lei. Un ``stalled`` resta nel suo record e nella riga di Impostazioni:
    qui non e' lavoro in corso.
    """
    subagents = _attr(agent, "subagents", None)
    if subagents is None:
        return 0
    states = _call(subagents, "live_helper_states", ())
    try:
        items = list(states.values()) if isinstance(states, dict) else list(states or ())
    except TypeError:
        return 0
    running = 0
    for item in items:
        first = item[0] if isinstance(item, (tuple, list)) and item else item
        if str(first) == "running":
            running += 1
    return running


def _browser_sessions() -> int:
    """Le sessioni di browser che stanno lavorando **adesso**. Import pigro.

    Il modulo tira dentro Kotlin, quindi si importa solo qui.

    Non ``len(_SESSIONS)``, e nemmeno "una WebView viva": una sessione aperta e
    ferma non sta guidando niente. Contarla teneva su il processo per sempre —
    la notifica "sta lavorando" che non se ne andava piu' dopo una sessione di
    browser chiusa da un pezzo (07/12/2026), e la riga in Impostazioni che
    diceva ``المتصفح مفتوح``. Conta solo chi ha una chiamata in volo o una
    pagina appena mossa: v. :func:`_browser_busy`.
    """
    try:
        from jenny.agent.tools import browser
    except Exception:
        return 0
    sessions = _attr(browser, "_SESSIONS", None)
    if not isinstance(sessions, dict):
        return 0
    now = time.monotonic()
    busy = 0
    for session in list(sessions.values()):
        if getattr(session, "instance", None) is None:
            continue
        if _browser_busy(session, now):
            busy += 1
    return busy


def _browser_busy(session: Any, now: float) -> bool:
    """Una chiamata in volo (lucchetto preso) o una pagina appena mossa.

    Il lucchetto e' della sessione e ``browser._call`` lo tiene per tutta la
    durata: e' la definizione esatta di "la sta guidando". La finestra su
    ``last_use`` copre il ritorno anticipato di ``browser_open``, che lascia la
    pagina ancora in caricamento.
    """
    lock = getattr(session, "lock", None)
    locked = getattr(lock, "locked", None)
    if callable(locked):
        try:
            if locked():
                return True
        except Exception:
            pass
    last_use = getattr(session, "last_use", 0.0)
    if not isinstance(last_use, (int, float)):
        return False
    return (now - float(last_use)) < BROWSER_ACTIVE_WINDOW_S


def _pending_inbound(bus: Any) -> int:
    queue = _attr(bus, "inbound", None)
    qsize = _attr(queue, "qsize", None)
    if qsize is None:
        return 0
    try:
        return int(qsize())
    except Exception:
        return 0


def _next_due(cron: Any, now_ms: int) -> int | None:
    """La prima scadenza futura del cron, o ``None`` se non c'e' niente in agenda."""
    jobs = _call(cron, "list_jobs", ())
    soonest: int | None = None
    for job in jobs or ():
        state = _attr(job, "state", None)
        at = _attr(state, "next_run_at_ms", None)
        if not isinstance(at, int) or at <= now_ms:
            continue
        if soonest is None or at < soonest:
            soonest = at
    return soonest


# L'ultima fotografia, per la riga di stato in Impostazioni: il ciclo di vita
# la prende una volta al minuto e nessun altro la conserva. Vive qui e non nel
# container perche' e' la stessa cosa che si misura, e chi la legge (il comando
# ``gateway.status``) non deve avere in mano il container.
_LAST: IdleReport | None = None


def last_report() -> IdleReport | None:
    """L'ultima fotografia misurata, o ``None`` se il ciclo non ha ancora girato."""
    return _LAST


def idle_report(
    *,
    agent: Any = None,
    bus: Any = None,
    cron: Any = None,
    now_ms: int,
    browser_sessions: int | None = None,
) -> IdleReport:
    """Fotografa lo stato del gateway. Non dorme, non decide: misura."""
    global _LAST
    report = _measure(
        agent=agent, bus=bus, cron=cron, now_ms=now_ms, browser_sessions=browser_sessions,
    )
    _LAST = report
    return report


def _measure(
    *,
    agent: Any = None,
    bus: Any = None,
    cron: Any = None,
    now_ms: int,
    browser_sessions: int | None = None,
) -> IdleReport:
    """Il corpo di :func:`idle_report`, senza il ricordo dell'ultima misura."""
    busy = _busy_sessions(agent)
    if busy:
        return IdleReport(
            True, _pending_inbound(bus), None,
            "turn in corso: " + ", ".join(busy[:3]), "busy_turn",
        )

    helpers = _live_helpers(agent)
    if helpers:
        return IdleReport(True, _pending_inbound(bus), None, f"{helpers} aiutanti vivi", "helpers")

    sessions = _browser_sessions() if browser_sessions is None else browser_sessions
    if sessions:
        return IdleReport(
            True, _pending_inbound(bus), None, f"{sessions} sessioni di browser aperte", "browser",
        )

    pending = _pending_inbound(bus)
    if pending:
        return IdleReport(True, pending, None, f"{pending} messaggi in coda", "inbound")

    due = _next_due(cron, now_ms)
    if due is None:
        return IdleReport(False, 0, None, "niente in corso e niente in agenda", "idle_empty")
    return IdleReport(False, 0, due, "in attesa della prossima scadenza", "idle_scheduled")


def decide(report: IdleReport, *, now_ms: int, grace_ms: int = DEFAULT_GRACE_MS) -> Decision:
    """Dormire adesso, o restare su?

    L'unica cosa che tiene su il processo senza lavoro in corso e' una scadenza
    vicina: spegnersi per riaccendersi fra due minuti costa piu' di quel che
    risparmia (avvio di Python, WebView, riconnessione dei canali).
    """
    if report.running:
        return Decision(False, report.reason)
    if report.next_due_ms is None:
        return Decision(True, "niente in corso e niente in agenda")
    if report.next_due_ms - now_ms <= max(0, grace_ms):
        return Decision(False, "scadenza entro la tolleranza: " + report.reason)
    return Decision(True, "prossima scadenza fra " + str((report.next_due_ms - now_ms) // 1000) + "s")


@dataclass(frozen=True)
class SleepAnswer:
    """Cosa ha risposto Kotlin alla fotografia: dormire, e chi lo esegue."""

    sleep: bool
    shutdown: bool
    reason: str


def parse_sleep_answer(answer: str) -> SleepAnswer:
    """Legge la risposta di Kotlin senza fidarsi: nel dubbio si resta su.

    ``shutdown`` e' il campo su cui agisce il gateway, ed e' distinto da
    ``sleep`` apposta: ``sleep`` dice che Kotlin ha deciso il sonno, ``shutdown``
    dice che **tocca a Python spegnersi per bene** (drain dei turni, flush delle
    sessioni, snapshot, chiusura del db) prima che il service scenda. Fermare il
    service sotto un runtime ancora vivo lasciava Python e la WebView nel
    processo, con i canali aperti: era il sonno che non risparmiava niente.

    Una risposta vuota — host, test, CI, ponte assente — non e' un consenso a
    spegnersi, e nemmeno un JSON illeggibile: si resta su e si riprova al giro
    dopo.
    """
    if not answer:
        return SleepAnswer(False, False, "")
    try:
        payload = json.loads(answer)
    except (TypeError, ValueError):
        return SleepAnswer(False, False, "")
    if not isinstance(payload, dict):
        return SleepAnswer(False, False, "")
    reason = payload.get("reason")
    return SleepAnswer(
        sleep=payload.get("sleep") is True,
        shutdown=payload.get("shutdown") is True,
        reason=reason if isinstance(reason, str) else "",
    )
