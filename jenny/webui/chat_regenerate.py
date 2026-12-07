"""«Rifalla»: togliere l'ultima risposta e rifare lo stesso turno.

L'utente l'ha chiesto il 07/12/2026 (un pulsante accanto a Copia), e la cosa
che rende un «rigenera» vero e non una seconda bolla finta è **dove** si toglie
la risposta: dalla sessione, non solo dallo schermo. Il modello rilegge la
propria storia a ogni turno: se la vecchia risposta resta lì, la nuova arriva
dopo averla letta, e le due si somigliano per la ragione sbagliata (sta
continuando sé stessa, non rispondendo di nuovo).

Qui c'è la parte che si può sbagliare in silenzio, e quindi sta in un posto solo
e con i suoi test:

- **quali righe cadono**: dall'ultimo messaggio dell'utente in poi — la sua
  domanda *e* la risposta, perché il turno rifatto rimette la domanda. Un turno
  senza risposta (uno interrotto) non si rigenera: non c'è niente da togliere.
- **quando si rifiuta**: se qualcosa sta ancora scrivendo sotto quella sessione
  (un turno, un aiutante, l'autocompact), e se il turno ha **fatto** qualcosa —
  file scritti, promemoria creati. Rifarlo vorrebbe dire farlo due volte, e il
  secondo giro non annulla il primo: prima si torna a prima (``turn.undo``),
  poi si rifà. Il rifiuto lo dice con quel nome, non con «non posso».
- **cosa torna**: il testo da rimandare, e gli id dei turni tolti — che il
  chiamante usa per far sparire quelle bolle dal verbale.

Non manda niente e non parla con la rete: chi chiama (la RPC, o il canale) ha
la sessione, il bus e il verbale. Questo modulo è la decisione.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from jenny.agent.turn_work import read_row, turn_id_of
from jenny.session.keys import session_key_for_channel

# Le chiavi che non sono una domanda dell'utente: comandi e note interne.
_SKIP = ("_command",)


class RegenerateRefused(Exception):
    """Un «rifalla» che non si può fare, con il codice che la casa sa mostrare."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Regenerated:
    """Cosa è caduto, e cosa si rimanda."""

    text: str
    turns: list[str] = field(default_factory=list)
    dropped: int = 0


def _is_user(message: dict[str, Any]) -> bool:
    if message.get("role") != "user":
        return False
    return not any(message.get(key) for key in _SKIP)


def last_turn_index(messages: list[dict[str, Any]]) -> int | None:
    """Dove comincia l'ultimo scambio: l'indice della domanda, o ``None``.

    ``None`` anche quando la domanda è l'ultima riga: un turno senza risposta
    non ha niente da rigenerare, e togliere la domanda lascerebbe la chat muta.
    """
    for i in range(len(messages) - 1, -1, -1):
        message = messages[i]
        if not _is_user(message):
            continue
        has_answer = any(
            m.get("role") == "assistant" for m in messages[i + 1:] if not any(m.get(k) for k in _SKIP)
        )
        return i if has_answer else None
    return None


def turn_ids(messages: list[dict[str, Any]]) -> list[str]:
    """Gli id dei turni che quelle righe portano, senza doppioni e in ordine."""
    seen: list[str] = []
    for message in messages:
        turn = turn_id_of(message.get("metadata"))
        if turn and turn not in seen:
            seen.append(turn)
    return seen


def work_of(root: Any, turns: list[str]) -> dict[str, dict[str, Any]]:
    """Per ogni turno che ha lasciato qualcosa, la sua riga (``{}`` se niente)."""
    out: dict[str, dict[str, Any]] = {}
    for turn in turns:
        row = read_row(root, turn)
        if not row:
            continue
        if row.get("journals") or row.get("jobs"):
            out[turn] = row
    return out


def drop_last_turn(
    session_manager: Any,
    root: Any,
    chat_id: str,
    *,
    busy: tuple[str, ...] | list[str] = (),
) -> Regenerated:
    """Toglie l'ultimo scambio dalla sessione e torna cosa rimandare.

    Solleva :class:`RegenerateRefused` con ``busy``, ``nothing`` o ``work``.
    La sessione si salva **solo** quando si è deciso di procedere: un rifiuto
    non deve lasciare mezzo turno sul disco.
    """
    key = session_key_for_channel("websocket", chat_id)
    if key in set(busy):
        raise RegenerateRefused("busy", "she is still working on that chat")

    session = session_manager.get_or_create(key)
    messages: list[dict[str, Any]] = session.messages
    start = last_turn_index(messages)
    if start is None:
        raise RegenerateRefused("nothing", "there is no answer to redo")

    tail = messages[start:]
    text = str(tail[0].get("content") or "")
    if not text.strip():
        # Una domanda fatta solo di immagini: il testo non basta a rifarla, e
        # rimandare una stringa vuota aprirebbe un turno vuoto.
        raise RegenerateRefused("nothing", "that message has no text to redo")

    turns = turn_ids(tail)
    worked = work_of(root, turns)
    if worked:
        raise RegenerateRefused(
            "work",
            "that answer did something on the phone: undo it first, then redo the answer",
        )

    del messages[start:]
    session_manager.save(session)
    return Regenerated(text=text, turns=turns, dropped=len(tail))
