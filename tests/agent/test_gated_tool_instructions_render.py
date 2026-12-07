"""Cio' che il prompt insegna da qualche parte, lo insegna dove lo strumento c'e'.

Il difetto che questo test blocca (07/12/2026): `save_image` esisteva, il suo
paragrafo esisteva, ma il paragrafo stava dietro un cancello che in quello scope
non si apriva. Lo strumento arrivava al modello senza una riga che lo
spiegasse, e il modello lo usava a naso o non lo usava affatto.

La regola qui non e una lista di casi ma una derivazione: **ogni** nome di
strumento che un template nomina dentro un `has('...')` e' uno strumento che
qualche template insegna; se lo scope lo offre, il prompt di quello scope deve
nominarlo. Un nome nuovo in un cancello entra da solo in questo test.

Le eccezioni sono due, e ognuna ha la sua ragione scritta:
`COVERED_BY_FAMILY` per le famiglie che il prompt nomina in prosa (i `chrome_*`),
`CONTEXT_BOUND` per i blocchi che appartengono a un contesto che non e' la chat
normale. Il secondo test controlla che nessuna delle due liste insabbi uno
strumento che invece il prompt nomina gia'.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from jenny.agent.context import ContextBuilder
from jenny.agent.tools.loader import ToolLoader, declared_tool_name

_TEMPLATES = Path(__file__).resolve().parents[2] / "jenny" / "templates"

# Il prompt nomina la famiglia e i suoi membri in prosa, uno per uno costerebbe
# una riga a testa per dire la stessa cosa.
COVERED_BY_FAMILY: dict[str, str] = {
    "chrome_": "`chrome_*` (open, snapshot, click, type, back, return to app)",
}

# Il blocco vive in un contesto che non e' la chat normale: il tabellone e' di un
# quaderno, e la descrizione dello strumento porta il protocollo intero (azioni,
# drawer, «ogni scrittura conta come dell'utente»). Il test lo accetta solo con
# questa ragione scritta accanto.
CONTEXT_BOUND: dict[str, str] = {
    "board": (
        "il tabellone appartiene a un quaderno: il blocco si apre con "
        "place_kind == notebook, e la descrizione dello strumento porta il "
        "protocollo intero"
    ),
}

# Le scritture che l'orchestratore puo' fare da se': ognuna deve avere una riga.
WRITE_TOOLS = (
    "write_file",
    "edit_file",
    "apply_patch",
    "file_copy",
    "file_move",
    "file_delete",
    "file_mkdir",
    "save_image",
    "save_page_text",
    "save_to_phone_folder",
    "download_file",
)


def _gated_names() -> set[str]:
    """Ogni nome di strumento che un template insegna dentro un `has('...')`."""
    found: set[str] = set()
    for path in _TEMPLATES.rglob("*"):
        if path.is_file() and path.suffix in {".md", ".j2", ".txt"}:
            found |= set(re.findall(r"has\('([a-z_]+)'\)", path.read_text(encoding="utf-8")))
    return found


def _declared() -> dict[str, type]:
    return {
        name: cls
        for cls in ToolLoader().discover()
        if (name := declared_tool_name(cls))
    }


def _scope_names(scope: str) -> set[str]:
    return {
        name for name, cls in _declared().items()
        if scope in getattr(cls, "_scopes", {"core"})
    }


def _body(root: Path, *, scope: str) -> str:
    """Il prompt senza l'inventario generato in coda.

    L'inventario nomina ogni strumento offerto con la sua descrizione: contarlo
    qui vorrebbe dire che il test passa sempre. Si guarda quel che il prompt
    dice *prima*.
    """
    builder = ContextBuilder(
        root, orchestrator=scope == "orchestrator",
        available_tools=lambda: sorted(_scope_names(scope)),
    )
    return builder.build_system_prompt(include_memory_recent_history=False).rsplit(
        "\n\n---\n\n", 1
    )[0]


@pytest.fixture
def workspace(tmp_path: Path):
    from jenny.config import paths as paths_mod
    from jenny.runtime.context import get_runtime_context
    from jenny.utils.helpers import sync_workspace_templates

    previous = get_runtime_context().workspace_dir
    root = tmp_path / "workspace"
    root.mkdir(parents=True, exist_ok=True)
    paths_mod.set_workspace_dir(str(root))
    sync_workspace_templates(root, silent=True)
    try:
        yield root
    finally:
        paths_mod.set_workspace_dir(str(previous) if previous else "")


@pytest.mark.parametrize("scope", ["orchestrator", "core"])
def test_every_gated_tool_is_named_where_it_is_offered(workspace, scope):
    body = _body(workspace, scope=scope)
    missing = []
    for name in sorted(_gated_names() & _scope_names(scope)):
        if f"`{name}`" in body or name in body:
            continue
        if name in CONTEXT_BOUND:
            continue
        family = next((f for f in COVERED_BY_FAMILY if name.startswith(f)), None)
        if family is not None and COVERED_BY_FAMILY[family] in body:
            continue
        missing.append(name)

    assert not missing, (
        f"Lo scope '{scope}' offre {missing}, e il prompt non dice niente su di "
        "loro: il blocco che li insegna sta dietro un cancello che qui non si "
        "apre. O si apre il cancello, o si aggiunge la riga, oppure si scrive la "
        "ragione in CONTEXT_BOUND."
    )


@pytest.mark.parametrize("scope", ["orchestrator", "core"])
def test_every_write_tool_it_has_is_taught(workspace, scope):
    """Il caso `save_image`: uno strumento che scrive, offerto e non spiegato."""
    body = _body(workspace, scope=scope)
    missing = [
        name for name in WRITE_TOOLS
        if name in _scope_names(scope) and f"`{name}`" not in body and name not in body
    ]
    assert not missing, (
        f"Lo scope '{scope}' puo' scrivere con {missing} e il prompt non lo "
        "nomina: una scrittura senza istruzione e' quella che finisce nel posto "
        "sbagliato."
    )


def test_the_context_bound_list_does_not_hide_what_is_taught(workspace):
    """Una voce che il prompt nomina in *ogni* scope che la offre va tolta.

    Solo `CONTEXT_BOUND`: la famiglia dei `chrome_*` e' una regola sola, e che
    il prompt nomini `chrome_return_to_app` in prosa non la rende inutile (gli
    altri dieci membri restano senza nome). E un'eccezione che serve in uno
    scope solo resta, perche' e' li' che il blocco non si apre.
    """
    taught_everywhere = []
    for name in CONTEXT_BOUND:
        scopes = [s for s in ("orchestrator", "core") if name in _scope_names(s)]
        if scopes and all(f"`{name}`" in _body(workspace, scope=s) for s in scopes):
            taught_everywhere.append(name)
    assert not taught_everywhere, (
        f"Voci non piu' necessarie: {taught_everywhere}. Il prompt le nomina in "
        "ogni scope che le offre, quindi l'eccezione va tolta."
    )
