"""Un guasto del trasporto non arriva mai all'utente (round kira15)."""

from __future__ import annotations

import asyncio

from jenny.agent.tools import browser as b


def test_an_unreadable_bridge_answer_never_says_undecodable() -> None:
    for raw in ("null", "", "not json at all", "[1,2]", 'x' * 500):
        out = b._decode(raw)
        assert out["transport"] is True
        assert "undecodable" not in out["error"]
        assert "bridge" not in out["error"]


def test_a_good_answer_is_unchanged() -> None:
    assert b._decode('{"ok": true}') == {"ok": True}
    assert b._decode('"{\\"ok\\": true}"') == {"ok": True}


def test_transport_errors_are_recognised_and_page_errors_are_not() -> None:
    assert b._cdp_transport_error({"error": "Runtime.evaluate did not answer within 20000ms"})
    assert b._cdp_transport_error({"error": "the devtools connection is closed"})
    assert b._cdp_transport_error({"transport": True, "error": "x"})
    assert b._cdp_transport_error({"unsupported": "cdpCall"})
    assert b._cdp_transport_error([]) is not None
    assert b._cdp_transport_error({"result": {"value": "x"}}) is None
    assert b._cdp_transport_error({"error": "Cannot find context with specified id"}) is None


def test_there_is_no_backup_engine_and_no_notice_about_one() -> None:
    """Round kira17.3: un motore solo per sessione, e quando cade si dice."""

    import pathlib

    assert not hasattr(b, "_fallback_notice")
    source = pathlib.Path(b.__file__).read_text(encoding="utf-8")
    assert "backup engine" not in source
    assert "engine=js reason=cdp dropped" not in source
    assert "_js_after_cdp_loss" not in source


def test_the_log_records_the_first_bytes(tmp_path) -> None:
    class Ctx:
        def getFilesDir(self):  # noqa: N802
            class F:
                def getAbsolutePath(self):  # noqa: N802
                    return str(tmp_path)
            return F()

    b._LOG_PATH.clear()
    b._engine_log("engine=js reason=test", Ctx())
    b._decode("garbage-frame")
    text = (tmp_path / "workspace" / "kira-log.txt").read_text(encoding="utf-8")
    b._LOG_PATH.clear()
    assert "engine=js reason=test" in text
    assert "garbage-frame" in text and "67 61 72" in text


def test_a_down_cdp_snapshot_says_so_instead_of_switching_engines() -> None:
    async def run() -> None:
        class Cfg:
            timeout = 5
            max_snapshot_chars = 100
            max_read_chars = 100
            idle_close_s = 60
            max_sessions = 1
            engine = "v2"

        tool = b.BrowserSnapshotTool(object(), Cfg())

        class Down:
            async def snapshot(self, n):
                raise b.CdpDown("socket closed")

        async def fake_cdp():
            return Down()

        calls = []

        async def fake_bridge(method, *a, **k):
            calls.append(method)
            return {"error": "stop here"}

        tool._cdp = fake_cdp
        tool._bridge = fake_bridge
        out = await tool.execute()
        # Nessun altro motore viene chiamato: i ref in mano al modello sono di
        # uno solo, e leggerli con l'altro vorrebbe dire toccare altro.
        assert calls == []
        assert out == b._engine_unavailable()
        assert "devtools" not in out.lower() and "socket" not in out.lower()
        assert tool._cdp_engine is None

    asyncio.run(run())


# ---------------------------------------------------------------- i due target

_UI = {
    "id": "ui",
    "url": "http://127.0.0.1:18790/html-mobile/workshop.html?mode=chat",
    "webSocketDebuggerUrl": "ws://127.0.0.1:18790/devtools/page/UI",
}
_PAGE = {
    "id": "page",
    "url": "https://aistudio.google.com/prompts/new_chat",
    "webSocketDebuggerUrl": "ws://127.0.0.1:18790/devtools/page/PAGE",
}


def test_the_page_wins_over_kira_own_interface_even_when_it_is_listed_first() -> None:
    from jenny.agent.tools.browser_cdp import choose_target

    chosen, why = choose_target([_UI, _PAGE], "https://aistudio.google.com/prompts/new_chat")
    assert why == ""
    assert chosen is not None and chosen["id"] == "page"


def test_the_same_page_under_a_query_change_is_still_found() -> None:
    from jenny.agent.tools.browser_cdp import choose_target

    moved = dict(_PAGE, url="https://aistudio.google.com/prompts/new_chat?authuser=0")
    chosen, why = choose_target([_UI, moved], "https://aistudio.google.com/prompts/new_chat")
    assert why == ""
    assert chosen is not None and chosen["id"] == "page"


def test_an_ambiguous_list_is_refused_instead_of_guessing() -> None:
    from jenny.agent.tools.browser_cdp import choose_target

    other = {
        "id": "other",
        "url": "https://example.test/x",
        "webSocketDebuggerUrl": "ws://127.0.0.1:18790/devtools/page/OTHER",
    }
    chosen, why = choose_target([_UI, other], "https://aistudio.google.com/")
    assert chosen is None
    assert "aistudio" in why and "127.0.0.1" in why


def test_the_kira_interface_is_never_chosen_on_its_own_when_a_page_is_expected() -> None:
    from jenny.agent.tools.browser_cdp import choose_target

    chosen, why = choose_target([_UI], "https://aistudio.google.com/")
    assert chosen is None and why


# ------------------------------------------------------------ l'aggancio

class _Cfg:
    timeout = 5
    max_snapshot_chars = 100
    max_read_chars = 100
    idle_close_s = 60
    max_sessions = 1
    engine = "v2"


def test_an_attach_that_answers_json_is_a_working_engine() -> None:
    """12/12: un ``""`` di successo e' stato letto come ponte morto."""

    async def run() -> None:
        tool = b.BrowserSnapshotTool(object(), _Cfg())
        answers = {
            "cdpTargets": {"targets": [{
                "url": "https://aistudio.google.com/",
                "webSocketDebuggerUrl": "ws://127.0.0.1:18790/devtools/page/1",
            }]},
            "browserUrl": {"url": "https://aistudio.google.com/"},
            "cdpAttach": {"ok": True, "page": "https://aistudio.google.com/"},
        }

        async def fake_bridge(method, *args, **kwargs):
            return answers.get(method, {})

        tool._bridge = fake_bridge
        engine = await tool._cdp()
        assert engine is not None
        assert tool._session.engine_choice == "cdp"

    asyncio.run(run())


def test_an_attach_that_answers_nothing_is_still_a_dead_engine() -> None:
    async def run() -> None:
        tool = b.BrowserSnapshotTool(object(), _Cfg())
        answers = {
            "cdpTargets": {"targets": [{
                "url": "https://aistudio.google.com/",
                "webSocketDebuggerUrl": "ws://127.0.0.1:18790/devtools/page/1",
            }]},
            "browserUrl": {"url": "https://aistudio.google.com/"},
            "cdpAttach": {"transport": True, "error": "the bridge did not answer"},
        }

        async def fake_bridge(method, *args, **kwargs):
            return answers.get(method, {})

        tool._bridge = fake_bridge
        assert await tool._cdp() is None

    asyncio.run(run())


def test_an_attach_that_says_why_is_reported_verbatim() -> None:
    async def run() -> None:
        tool = b.BrowserSnapshotTool(object(), _Cfg())
        answers = {
            "cdpTargets": {"targets": [{
                "url": "https://aistudio.google.com/",
                "webSocketDebuggerUrl": "ws://127.0.0.1:18790/devtools/page/1",
            }]},
            "browserUrl": {"url": "https://aistudio.google.com/"},
            "cdpAttach": {"ok": False, "why": "the devtools websocket would not open"},
        }

        async def fake_bridge(method, *args, **kwargs):
            return answers.get(method, {})

        tool._bridge = fake_bridge
        assert await tool._cdp() is None
        assert "websocket" in str(tool._cdp_reason)

    asyncio.run(run())


def test_the_probe_measures_the_three_things_that_failed_on_his_phone() -> None:
    """12/12: aggancio senza indirizzo, lettura su about:blank, tocco fuori schermo."""

    import pathlib

    root = (
        pathlib.Path(__file__).resolve().parents[2]
        / "android/app/src/main/java/com/flagdizero/jenny"
    )
    probe = (root / "CdpProbe.kt").read_text(encoding="utf-8")
    bridge = (root / "JennyBrowserBridge.kt").read_text(encoding="utf-8")
    # 1. l'aggancio dice a cosa si e' agganciato, e risponde JSON
    assert 'put("ok", true).put("page"' in bridge
    assert 'step=attach' in probe and "page=" in probe
    # 2. la pagina e' pronta prima di essere letta
    assert "waitReady" in probe and "document.readyState" in probe
    # 3. il tocco cade sull'elemento: viewport, non documento
    assert "scrollIntoView" in probe
    assert "getBoundingClientRect" in probe
    assert "document.elementFromPoint" in probe
    assert "DOM.getBoxModel" not in probe
