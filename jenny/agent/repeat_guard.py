"""Il freno ai giri che si ripetono (``agent.repeat_guard``).

Perche' esiste, in una riga: l'08/12/2026 l'utente ha guardato Kira rifare lo
stesso ciclo — scrivi il prompt, genera, apri la modifica, premi salva, il
salvataggio fallisce, torna indietro — finche' non l'ha fermata lui. Nessun
errore, nessun messaggio: solo lo stesso giro. Il prompt diceva gia' «non
ripetere», e non e' servito: una regola scritta nel testo e' un consiglio, e un
consiglio non ferma un loop.

Qui la regola sta nel motore, dove i fatti ci sono: ogni chiamata e' **azione +
esito**. Quando la stessa azione torna due volte con lo stesso esito, la terza
non parte. Il modello riceve un rifiuto che gli dice cosa ha gia' provato e che
ha due strade sole: cambiare strada, o fermarsi e dire all'utente cosa non ha
funzionato. Nessun tentativo silenzioso, mai.

Cosa **non** e' un loop: un'attesa che torna uguale (``wait``), uno snapshot di
una pagina che non e' cambiata, una lettura ripetuta. Quelli hanno un tetto piu'
alto e non fermano il turno.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

# Le azioni il cui esito identico e' normale: guardare una pagina ferma,
# aspettare, rileggere un file. Non sono tentativi di cambiare il mondo, quindi
# il tetto e' piu' alto e il rifiuto arriva solo se davvero non si muove niente.
POLLING_TOOLS = frozenset({
    "browser_snapshot", "browser_screenshot", "wait", "sleep", "read_file",
    "list_files", "list_dir", "get_time",
})

POLLING_LIMIT = 4
IDENTICAL_LIMIT = 2
# Quante volte il modello puo' insistere su un'azione bloccata prima che il
# turno smetta di eseguire qualunque cosa e resti solo la risposta all'utente.
MAX_REFUSALS = 2

REFUSAL_DETAIL = "refused: repeat guard"


def _canon(value: Any) -> str:
    """Una forma stabile degli argomenti: due chiamate uguali hanno la stessa."""
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return repr(value)


def _digest(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:16]


def _clip(text: str, limit: int = 220) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


class RepeatGuard:
    """Tiene la memoria di un run: azione, esito, e i giri che si chiudono.

    Vive quanto il run (uno per ``AgentRunSpec``), quindi il suo «due volte» e'
    dentro il turno e non attraverso i turni: un utente che rifa' la stessa
    richiesta domani ha diritto alla stessa risposta di oggi.
    """

    def __init__(self) -> None:
        # (azione, esito) in ordine: serve ai cicli, non solo alle ripetizioni.
        self._steps: list[tuple[str, str]] = []
        self._names: list[str] = []
        self._seen: dict[tuple[str, str], int] = {}
        self._blocked: dict[str, str] = {}
        self._refusals: dict[str, int] = {}
        self.halted = False
        self.reason: str | None = None

    # ---------------------------------------------------------------- lettura

    @property
    def blocked(self) -> dict[str, str]:
        """Le azioni fermate, con la ragione che si e' vista."""
        return dict(self._blocked)

    def before(self, name: str, arguments: Any) -> str | None:
        """Il rifiuto da dare al modello, o ``None`` se questa chiamata puo' partire."""
        if self.halted:
            return (
                "Stopped: this turn has already repeated the same failing action and cannot "
                "run another tool. Do not call any more tools. Answer the user now, in their "
                "language, and say what failed and what you tried: "
                + (self.reason or "the same action kept returning the same result")
            )
        key = f"{name}:{_digest(_canon(arguments))}"
        why = self._blocked.get(key)
        if why is None:
            return None
        count = self._refusals.get(key, 0) + 1
        self._refusals[key] = count
        if count >= MAX_REFUSALS:
            self.halted = True
            return self.before(name, arguments)
        return (
            f"Stopped: you already ran this exact call twice and it gave the same result both "
            f"times ({why}). Running it a third time will not change anything. Do not call it "
            f"again. Do one of two things: take a different route to the goal, or stop and tell "
            f"the user what failed and why, in their language."
        )

    def record(self, name: str, arguments: Any, result: Any) -> None:
        """Segna l'esito di una chiamata eseguita e cerca il giro che si chiude."""
        text = result if isinstance(result, str) else _canon(result)
        outcome = _digest(text)
        key = f"{name}:{_digest(_canon(arguments))}"
        self._steps.append((key, outcome))
        self._names.append(name)
        self._seen[(key, outcome)] = self._seen.get((key, outcome), 0) + 1

        limit = POLLING_LIMIT if name in POLLING_TOOLS else IDENTICAL_LIMIT
        if self._seen[(key, outcome)] >= limit:
            self._block(key, f"{name} returned the same result {limit} times: {_clip(text)}")
            return
        self._detect_cycle()

    # --------------------------------------------------------------- interno

    def _block(self, key: str, why: str) -> None:
        if key in self._blocked:
            return
        self._blocked[key] = _clip(why)
        self.reason = self._blocked[key]

    def _detect_cycle(self) -> None:
        """Un giro di piu' passi che si ripete uguale: stessa sequenza, stessi esiti.

        Il ciclo dell'utente non era una chiamata sola: era prompt, genera,
        modifica, salva, indietro. Ogni passo era diverso dal precedente, e
        ognuno tornava uguale a se stesso al giro dopo. Si riconosce confrontando
        la coda con quella di prima, per ogni lunghezza plausibile.
        """
        steps = self._steps
        for span in range(2, 7):
            if len(steps) < span * 2:
                break
            if steps[-span:] == steps[-2 * span : -span]:
                keys = {key for key, _ in steps[-span:]}
                names = ", ".join(dict.fromkeys(self._names[-span:]))
                why = f"the same {span}-step cycle ran twice with the same results ({names})"
                for key in keys:
                    self._block(key, why)
                return
