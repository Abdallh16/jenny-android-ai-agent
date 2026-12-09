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


def test_the_fallback_is_announced_once_and_in_plain_words() -> None:
    """Round kira16: il ripiego si dice, una volta, senza parole del trasporto."""

    class Session:
        pass

    session = Session()
    first = b._fallback_notice(session, "the devtools socket is not there", None)
    second = b._fallback_notice(session, "the devtools socket is not there", None)
    assert first and "backup engine" in first
    assert second == ""
    for word in ("devtools", "websocket", "socket", "undecodable", "Chrome"):
        assert word not in first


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


def test_a_down_cdp_snapshot_falls_back_to_the_js_engine() -> None:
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
        assert calls == ["snapshot"]
        assert "undecodable" not in out and "devtools" not in out.lower()
        assert tool._cdp_engine is None

    asyncio.run(run())
