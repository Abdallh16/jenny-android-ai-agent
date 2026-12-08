"""Un follow-up continua dalla pagina viva, non da una nuova.

Il caso (08/12/2026): Gemini generava l'immagine, il download non arrivava, e
al «riprova» lei **ricominciava da capo** — riapriva il sito, riscriveva il
prompt. La pagina era ancora aperta, ma `browser_open` sullo stesso indirizzo
la ricaricava: e una ricarica butta via proprio quel che la pagina aveva in
mano (un'immagine generata vive in un `blob:` che esiste solo li').

Qui si fissa la regola: stesso indirizzo = stessa pagina, niente ricarica.
"""

from __future__ import annotations

from jenny.agent.tools.browser import _same_page


def test_the_same_address_is_the_same_page() -> None:
    assert _same_page("https://aistudio.google.com/app/prompts", "https://aistudio.google.com/app/prompts")


def test_a_trailing_slash_is_not_another_page() -> None:
    assert _same_page("https://aistudio.google.com/app/", "https://aistudio.google.com/app")


def test_a_fragment_is_not_another_page() -> None:
    assert _same_page("https://example.com/page#results", "https://example.com/page")


def test_the_default_port_is_not_another_page() -> None:
    assert _same_page("https://example.com:443/page", "https://example.com/page")
    assert _same_page("http://example.com:80/page", "https://example.com/page")


def test_another_page_is_another_page() -> None:
    assert not _same_page("https://example.com/a", "https://example.com/b")
    assert not _same_page("https://example.com/a", "https://other.example.com/a")


def test_an_empty_address_is_never_the_same_page() -> None:
    """Una sessione senza pagina non deve passare per «gia' aperta»."""
    assert not _same_page("", "https://example.com/a")
    assert not _same_page("https://example.com/a", "")
