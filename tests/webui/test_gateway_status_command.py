"""La riga di stato dice perche' Kira e' sveglia, e quando torna a dormire.

Nasce dal difetto del 7/12/2026: il sonno per inattivita' c'era, ma qualcosa la
riaccendeva, e dal telefono — senza logcat — "non dorme" e "dorme ma si
riaccende" erano la stessa cosa. Il comando restituisce il motivo dell'ultimo
giro come **codice** (`settings.gateway.reason.<code>`), non come frase: il
testo italiano che finisce nel log non deve arrivare allo schermo di chi legge
in arabo.
"""

from __future__ import annotations

from types import SimpleNamespace

from jenny.runtime import lifecycle
from jenny.webui import gateway_commands


class _Cron:
    def __init__(self, at: int | None) -> None:
        self._at = at

    def list_jobs(self):
        if self._at is None:
            return ()
        return (SimpleNamespace(state=SimpleNamespace(next_run_at_ms=self._at)),)


async def test_the_row_says_why_she_is_awake() -> None:
    lifecycle.idle_report(now_ms=1_000)
    out = await gateway_commands.gateway_status(None, {})
    assert out["ok"] is True
    assert out["awake"] is True, "il comando gira dentro il gateway: se risponde, e' sveglia"
    assert out["code"] == "idle_empty"


async def test_a_turn_in_progress_is_a_reason_to_stay_up() -> None:
    agent = SimpleNamespace(busy_session_keys=lambda: ("chat-1",))
    report = lifecycle.idle_report(agent=agent, now_ms=1_000)
    out = await gateway_commands.gateway_status(None, {})
    assert report.running is True
    assert out["code"] == "busy_turn"


async def test_the_next_due_job_comes_back_as_a_time() -> None:
    lifecycle.idle_report(cron=_Cron(5_000_000), now_ms=1_000)
    out = await gateway_commands.gateway_status(None, {})
    assert out["code"] == "idle_scheduled"
    assert out["nextDueMs"] == 5_000_000, "la riga mostra fra quanto si risveglia"


async def test_every_reason_has_a_translation() -> None:
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "jenny/templates/ui/assets/i18n"
    codes = {
        "busy_turn", "helpers", "browser", "inbound", "idle_empty", "idle_scheduled",
        "keep_awake", "unknown",
    }
    for lang in ("en", "ar", "it"):
        block = json.loads((root / f"{lang}.json").read_text(encoding="utf-8"))
        reasons = block["settings"]["gateway"]["reason"]
        assert set(reasons) == codes, f"{lang}: {sorted(set(reasons) ^ codes)}"


async def test_the_switch_saves_what_kotlin_reports(monkeypatch) -> None:
    from jenny.runtime import kira_lifecycle

    seen: list[bool] = []

    async def fake_set(enabled: bool) -> bool:
        seen.append(enabled)
        return enabled

    monkeypatch.setattr(kira_lifecycle, "set_keep_awake", fake_set)
    out = await gateway_commands.gateway_keep_awake(None, {"enabled": True})
    assert seen == [True], "l'interruttore deve arrivare a Kotlin, non fermarsi in Python"
    assert out == {"ok": True, "keepAwake": True}
