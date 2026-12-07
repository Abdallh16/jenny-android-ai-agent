"""La schermata che si vede per prima non parla inglese a chi ha il telefono in arabo.

Il difetto (audit della shell, 07/12/2026): la schermata di avvio e quella di
errore avevano le frasi scritte dentro il layout — "Loading...", "Connection
failed", "Could not connect to the gateway server.", "Retry". Android traduce
solo cio' che e' una risorsa, quindi il primo schermo dell'app restava inglese
su un telefono arabo, in mezzo a un'interfaccia che araba lo e'.

Questo test e' la regola, non l'elenco: in un layout nessuna `android:text` o
`android:hint` puo' portare una frase scritta a mano; ogni testo viene da
`@string/...`, e ogni `@string/...` citato deve esistere davvero.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_RES = Path(__file__).resolve().parents[1] / "android" / "app" / "src" / "main" / "res"
_LAYOUTS = sorted((_RES / "layout").glob("*.xml"))
_TEXT = re.compile(r'android:(?:text|hint)="([^"]*)"')
_REF = re.compile(r"^@string/([A-Za-z0-9_]+)$")


def _declared(folder: str) -> set[str]:
    path = _RES / folder / "strings.xml"
    return set(re.findall(r'<string name="([^"]+)"', path.read_text(encoding="utf-8")))


def test_the_layouts_are_there() -> None:
    assert _LAYOUTS, "nessun layout sotto android/app/src/main/res/layout"


@pytest.mark.parametrize("layout", _LAYOUTS, ids=lambda p: p.name)
def test_no_layout_writes_its_own_text(layout: Path) -> None:
    written = [
        value for value in _TEXT.findall(layout.read_text(encoding="utf-8"))
        if not value.startswith(("@string/", "?", "@android:"))
    ]
    assert not written, (
        f"{layout.name} scrive il testo a mano: {written}. Una frase scritta nel "
        "layout non passa da nessuna traduzione: va in res/values/strings.xml "
        "(e in values-ar/ per l'arabo)."
    )


@pytest.mark.parametrize("layout", _LAYOUTS, ids=lambda p: p.name)
def test_every_string_a_layout_asks_for_exists(layout: Path) -> None:
    declared = _declared("values")
    missing = []
    for value in _TEXT.findall(layout.read_text(encoding="utf-8")):
        match = _REF.match(value)
        if match and match.group(1) not in declared:
            missing.append(match.group(1))
    assert not missing, f"{layout.name} chiede stringhe che non esistono: {missing}"


def test_the_screens_he_sees_first_are_arabic_too() -> None:
    """Le frasi della schermata di avvio e di errore hanno una versione araba.

    Non tutte le stringhe devono averla (un nome di marca resta com'e'), ma
    quelle che leggono "Loading..." e "Connection failed" si'.
    """
    arabic = _declared("values-ar")
    needed = {"loading_text", "error_title", "error_text", "retry_label"}
    assert needed <= arabic, f"mancano in values-ar: {sorted(needed - arabic)}"
