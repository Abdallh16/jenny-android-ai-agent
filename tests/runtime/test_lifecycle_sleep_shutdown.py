"""Lo spegnimento voluto: chi lo chiede, chi lo esegue, e cosa non cambia.

Due cose si fissano qui. La prima: una risposta di Kotlin **non** e' un
consenso a spegnersi se non lo dice esplicitamente (``shutdown``) — e' su quel
campo che il gateway esce dal suo ``run()``, e un JSON illeggibile o un ponte
assente devono lasciarlo su. La seconda: ``_await_workers`` non e' piu' un
``gather`` nudo. Una richiesta di sonno fa uscire i worker per le buone (canali
chiusi, niente cancel a meta' turno), ma un crash continua ad arrivare al
chiamante: i retry di ``run_gateway`` devono vedere i crash e solo i crash.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from jenny.runtime import container as container_module
from jenny.runtime.container import GatewayContainer
from jenny.runtime.lifecycle import parse_sleep_answer


def _container(*, agent: Any = None, channels: Any = None) -> GatewayContainer:
    """Un contenitore senza grafo: qui si provano solo i tre metodi dello stop.

    ``__new__`` e non il costruttore: ``GatewayContainer(config)`` vuole un
    ``Config`` intero e popola mezzo runtime, e niente di tutto cio' partecipa
    a questa decisione.
    """
    made = GatewayContainer.__new__(GatewayContainer)
    made._stop_event = asyncio.Event()
    made._stop_reason = None
    made._channels_stopped = False
    made._agent = agent
    made.channels = channels
    return made


# -- la risposta di Kotlin ---------------------------------------------------


def test_an_empty_answer_is_not_a_consent_to_sleep() -> None:
    answer = parse_sleep_answer("")
    assert answer.sleep is False
    assert answer.shutdown is False


def test_an_unreadable_answer_is_not_a_consent_to_sleep() -> None:
    for junk in ("nope", "[]", "null", '{"sleep":', "42"):
        answer = parse_sleep_answer(junk)
        assert answer.shutdown is False, junk


def test_sleep_alone_does_not_ask_python_to_shut_down() -> None:
    """Il vecchio contratto: Kotlin dorme da solo e il service scende sotto un
    runtime ancora vivo. Letto qui, non e' una richiesta di spegnimento."""
    answer = parse_sleep_answer('{"sleep": true, "reason": "nothing to do"}')
    assert answer.sleep is True
    assert answer.shutdown is False
    assert answer.reason == "nothing to do"


def test_shutdown_is_what_makes_python_exit() -> None:
    answer = parse_sleep_answer('{"sleep": true, "shutdown": true, "reason": "idle"}')
    assert answer.sleep is True
    assert answer.shutdown is True
    assert answer.reason == "idle"


def test_a_missing_reason_is_an_empty_string_not_none() -> None:
    answer = parse_sleep_answer('{"sleep": true, "shutdown": true}')
    assert answer.reason == ""


# -- l'attesa dei worker -----------------------------------------------------


async def test_without_a_request_the_workers_are_awaited_as_before() -> None:
    done: list[int] = []

    async def worker(n: int) -> None:
        await asyncio.sleep(0.01)
        done.append(n)

    made = _container()
    await made._await_workers([worker(1), worker(2)])
    assert done == [1, 2]
    assert made._channels_stopped is False


async def test_a_crashing_worker_still_reaches_the_caller() -> None:
    """Un crash non deve diventare un sonno silenzioso: e' la strada su cui
    ``android_entry`` ritenta, e sparirebbe se lo stop la assorbisse."""

    async def boom() -> None:
        raise RuntimeError("boom")

    made = _container()
    with pytest.raises(RuntimeError, match="boom"):
        await made._await_workers([boom()])


async def test_a_sleep_request_lets_the_workers_leave_on_their_own() -> None:
    released = asyncio.Event()

    def request_stop() -> None:
        released.set()

    async def channels_stop() -> None:
        released.set()

    async def agent_loop() -> None:
        await released.wait()

    async def channel_start() -> None:
        await released.wait()

    made = _container(
        agent=SimpleNamespace(request_stop=request_stop),
        channels=SimpleNamespace(stop=channels_stop),
    )
    waiting = asyncio.create_task(made._await_workers([agent_loop(), channel_start()]))
    await asyncio.sleep(0.01)
    await made.request_stop("idle: nothing to do")
    await asyncio.wait_for(waiting, timeout=1.0)

    assert released.is_set()
    assert made._channels_stopped is True
    assert made._stop_reason == "idle: nothing to do"


async def test_workers_that_ignore_the_request_are_cancelled_in_the_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """La rete: un drain appeso non deve tenere su il runtime per sempre."""
    monkeypatch.setattr(container_module, "STOP_WAIT_S", 0.05)

    async def channels_stop() -> None:
        return None

    async def stubborn() -> None:
        await asyncio.sleep(60)

    made = _container(channels=SimpleNamespace(stop=channels_stop))
    waiting = asyncio.create_task(made._await_workers([stubborn()]))
    await asyncio.sleep(0.01)
    await made.request_stop("idle")
    await asyncio.wait_for(waiting, timeout=2.0)
    assert made._channels_stopped is True


async def test_a_second_request_keeps_the_first_reason() -> None:
    made = _container()
    await made.request_stop("first")
    await made.request_stop("second")
    assert made._stop_reason == "first"
