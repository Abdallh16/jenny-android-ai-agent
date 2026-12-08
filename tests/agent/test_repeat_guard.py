"""Il freno ai giri che si ripetono (``agent.repeat_guard``).

L'08/12/2026 Kira ha rifatto lo stesso giro — genera, apri, salva, il
salvataggio fallisce, indietro — finche' l'utente non l'ha fermata. Questi test
tengono ferma la regola: la stessa azione con lo stesso esito due volte, e la
terza non parte.
"""

from __future__ import annotations

from jenny.agent.repeat_guard import POLLING_LIMIT, RepeatGuard


def _run(guard: RepeatGuard, name: str, args: dict, result: str, times: int = 1) -> list[str | None]:
    verdicts: list[str | None] = []
    for _ in range(times):
        verdicts.append(guard.before(name, args))
        if verdicts[-1] is None:
            guard.record(name, args, result)
    return verdicts


def test_third_identical_call_is_refused() -> None:
    guard = RepeatGuard()
    assert _run(guard, "browser_act", {"ref": "12"}, "Error: save button not reachable", 2) == [
        None,
        None,
    ]
    refusal = guard.before("browser_act", {"ref": "12"})
    assert refusal is not None
    assert "same result both times" in refusal
    assert "different route" in refusal


def test_a_result_that_changes_is_not_a_loop() -> None:
    """Il salvataggio che a volte passa non e' un giro: alterna, non ripete."""
    guard = RepeatGuard()
    for step in range(6):
        assert guard.before("browser_act", {"ref": "12"}) is None
        guard.record("browser_act", {"ref": "12"}, f"page now shows {step} images")


def test_a_different_action_is_not_a_loop() -> None:
    guard = RepeatGuard()
    _run(guard, "browser_act", {"ref": "12"}, "Error: save failed", 2)
    assert guard.before("browser_act", {"ref": "13"}) is None
    assert guard.before("browser_open", {"url": "https://example.test"}) is None


def test_arguments_order_does_not_hide_a_repeat() -> None:
    guard = RepeatGuard()
    _run(guard, "tool", {"a": 1, "b": 2}, "Error: nope", 2)
    assert guard.before("tool", {"b": 2, "a": 1}) is not None


def test_polling_a_still_page_is_allowed_longer() -> None:
    guard = RepeatGuard()
    for _ in range(POLLING_LIMIT):
        assert guard.before("browser_snapshot", {}) is None
        guard.record("browser_snapshot", {}, "same page")
    assert guard.before("browser_snapshot", {}) is not None


def test_a_multi_step_cycle_is_caught() -> None:
    """Il giro dell'utente: cinque passi diversi, ripetuti uguali."""
    guard = RepeatGuard()
    cycle = [
        ("browser_act", {"ref": "3"}, "typed the prompt"),
        ("browser_act", {"ref": "9"}, "clicked generate"),
        ("browser_act", {"ref": "11"}, "opened edit"),
        ("browser_act", {"ref": "14"}, "Error: save button not reachable"),
        ("browser_act", {"ref": "2"}, "went back"),
    ]
    for _ in range(2):
        for name, args, result in cycle:
            assert guard.before(name, args) is None
            guard.record(name, args, result)
    # Fermato. La ragione puo' venire dalla regola dell'azione singola (i passi
    # tornano uguali a se stessi) o da quella del ciclo: conta che il giro non
    # ricominci, non quale delle due l'ha visto per prima.
    assert guard.before("browser_act", {"ref": "14"}) is not None
    assert guard.reason


def test_insisting_on_a_blocked_call_ends_the_tools() -> None:
    guard = RepeatGuard()
    _run(guard, "browser_act", {"ref": "1"}, "Error: nope", 2)
    guard.before("browser_act", {"ref": "1"})
    guard.before("browser_act", {"ref": "1"})
    assert guard.halted is True
    # Da qui nessuno strumento parte piu': resta solo la risposta all'utente.
    assert guard.before("read_file", {"path": "a.txt"}) is not None


def test_a_refusal_does_not_become_the_new_thing_to_repeat() -> None:
    guard = RepeatGuard()
    _run(guard, "browser_act", {"ref": "1"}, "Error: nope", 2)
    guard.before("browser_act", {"ref": "1"})
    # Il rifiuto non passa da ``record`` (lo salta ``_execute_tools``): se ci
    # passasse, il rifiuto sarebbe l'esito da ripetere e il freno si
    # autoalimenterebbe.
    assert guard.before("browser_act", {"ref": "1"}) is not None
    assert guard.reason is not None
