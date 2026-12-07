"""Il motore di pagina di Kira si esegue in node, non solo si legge.

Il 07/12/2026 l'utente ha provato a cliccare e a scrivere dentro la pagina e ha
ricevuto «isDisabled is not defined»: il guard era stato aggiunto a `act()` in
``android/app/src/main/res/raw/browser_agent.js`` e la funzione che chiamava non
era mai stata scritta. Nessun test poteva vederlo, perché quel file veniva letto
e confrontato, mai eseguito.

Qui il file vero gira in node contro un DOM finto ma sufficiente (attributi,
testo, rettangoli, selettori semplici): ogni operazione — snapshot, click, type,
select, scroll, press, read, copy — passa dal motore, quindi un identificatore
che non esiste diventa un test rosso invece di una frase sul telefono.

Il banco è ``tests/js/browser_agent.test.js``, senza dipendenze: si può lanciare
a mano con ``node tests/js/browser_agent.test.js``.
"""

from __future__ import annotations

from pathlib import Path

from support.home_dom import requires_jsdom
from support.js_harness import requires_node, run_module

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "tests" / "js" / "browser_agent.test.js"
GUARD = ROOT / "tests" / "js" / "browser_network_guard.test.js"
FIXTURE = ROOT / "tests" / "js" / "browser_agent_google_fixture.test.js"


@requires_node
def test_the_injected_page_script_runs_against_a_dom_fixture() -> None:
    assert BENCH.exists(), f"manca il banco node: {BENCH}"
    out = run_module(BENCH, timeout=60)
    assert "checks passed" in out, out


@requires_node
def test_the_network_guard_runs_and_refuses_private_addresses() -> None:
    """L'altro script iniettato in ogni frame: eseguito, non solo letto."""
    assert GUARD.exists(), f"manca il banco node: {GUARD}"
    out = run_module(GUARD, timeout=60)
    assert "checks passed" in out, out


@requires_node
@requires_jsdom
def test_the_google_style_page_is_driven_for_real() -> None:
    """L'editor di AI Studio in piccolo: shadow root, input controllato, idratazione.

    Il 07/12/2026 l'utente vedeva il campo e il bottone e non riusciva ne' a
    scrivere ne' a premere. Quel caso qui e' una pagina vera in jsdom, con il
    motore vero: prima del motore nuovo il banco fallisce 8 prove su 11, dopo
    passano tutte. jsdom non e' una dipendenza del repo, quindi senza si salta.
    """
    assert FIXTURE.exists(), f"manca il banco node: {FIXTURE}"
    out = run_module(FIXTURE, timeout=120)
    assert "checks passed" in out, out
