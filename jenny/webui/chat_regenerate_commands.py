"""``chat.regenerate``: il «Rifalla» che arriva dal pulsante accanto a Copia.

La decisione (quali righe cadono, quando si rifiuta) sta in
``webui/chat_regenerate.py`` e non si tocca da qui: questo modulo fa le tre cose
che solo il composition root sa fare, e le fa in quest'ordine.

1. **La sessione.** ``drop_last_turn`` toglie domanda e risposta dalla storia
   che il modello rilegge. Un rifiuto (sta ancora scrivendo, non c'e' niente da
   rifare, il turno ha fatto qualcosa) esce da qui e non tocca niente altro.
2. **Il verbale.** ``rewind_last_turn`` toglie le stesse righe dal verbale, che
   e' cio' che la chat rilegge quando si ricarica. Senza questo passo la vecchia
   risposta tornerebbe a schermo sotto la nuova, e il pulsante avrebbe mentito.
3. **Niente rilancio da qui.** Il testo torna al client, che lo rimanda con la
   sua strada di sempre (``sendMessage``): e' l'unica che conosce lo scope, il
   turno in corso, la riconnessione e la riga utente nel verbale. Mandarlo dal
   server vorrebbe dire ricostruire quel giro a mano, e sbagliarlo in silenzio.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from loguru import logger

from jenny.session.keys import webui_transcript_key
from jenny.webui.chat_regenerate import RegenerateError, drop_last_turn
from jenny.webui.commands import CommandContext, CommandError, required_str
from jenny.webui.transcript_store import rewind_last_turn


async def chat_regenerate(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """``{chat_id}`` → ``{text, turns, dropped}``; il client rimanda *text*."""
    chat_id = required_str(params, "chat_id")
    sessions = ctx.session_manager
    if sessions is None:
        raise CommandError("unavailable", "regenerate needs the session manager")
    root = Path(ctx.get_workspace_root())
    try:
        out = drop_last_turn(
            sessions, root, chat_id, busy=tuple(ctx.busy_session_keys()),
        )
    except RegenerateError as exc:
        raise CommandError(exc.code, exc.message) from None

    # Il verbale non deve fermare il «Rifalla»: se la potatura fallisce la
    # sessione e' gia' stata ripulita, e il client puo' comunque rimandare la
    # domanda. Resta scritto nel log, perche' al prossimo ricaricamento la
    # vecchia risposta si rivedrebbe.
    try:
        rewind_last_turn(webui_transcript_key(chat_id))
    except Exception:  # noqa: BLE001 — un verbale illeggibile non annulla il giro
        logger.opt(exception=True).warning("regenerate: could not rewind the transcript")

    return {"text": out.text, "turns": out.turns, "dropped": out.dropped}


CHAT_COMMANDS = {
    "chat.regenerate": chat_regenerate,
}
