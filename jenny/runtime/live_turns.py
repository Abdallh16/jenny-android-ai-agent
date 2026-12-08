"""Quanti turni stanno girando **adesso**, in questo processo.

E' l'unica cosa che la notifica ha il diritto di chiamare «sta lavorando»
(08/12/2026, kira12). Prima lo decidevano cose che possono essere vere mentre
non gira niente: un lucchetto di sessione rimasto in piedi, un aiutante vivo,
un segno di vita negli ultimi dieci minuti. Un turno invece **esiste** quando
l'utente chiede qualcosa e sparisce quando lei risponde: il contatore lo alza
il loop all'ingresso e lo abbassa nel ``finally``, quindi non puo' restare su
dopo che il turno e' finito.

Niente primitive asyncio in una globale di modulo: il contatore e' protetto da
un lucchetto di thread, che non lega nessun event loop
(v. tests/runtime/test_loop_bound_globals.py).
"""

from __future__ import annotations

import threading

_lock = threading.Lock()
_active = 0


def begin() -> None:
    """Un turno comincia."""
    global _active
    with _lock:
        _active += 1


def end() -> None:
    """Un turno e' finito, bene o male."""
    global _active
    with _lock:
        _active = max(0, _active - 1)


def active() -> int:
    """Quanti turni stanno girando in questo istante."""
    with _lock:
        return _active
