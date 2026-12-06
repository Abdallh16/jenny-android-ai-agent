"""Streamable HTTP and legacy SSE MCP client, with bounded replies and sessions."""
from __future__ import annotations

import asyncio
import json
from contextlib import suppress
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from jenny.security.network import validate_url_target_async

MAX_REPLY = 2_000_000


class AuthRequiredError(RuntimeError):
    """The endpoint requires authorization."""


class McpClient:
    def __init__(self, url: str, token: str = "") -> None:
        self.url = url
        self.token = token
        self.session = ""
        self.protocol = "2025-03-26"
        self.sequence = 0
        self.ready = False
        self._lock = asyncio.Lock()
        self._legacy_endpoint = ""
        self._legacy_task: asyncio.Task | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self._endpoint_ready = asyncio.Event()
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(35, read=90), follow_redirects=False)

    async def _validate(self, url: str) -> None:
        if urlsplit(url).scheme != "https":
            raise ValueError("MCP requires an HTTPS endpoint")
        ok, error = await validate_url_target_async(url)
        if not ok:
            raise ValueError(error)

    def _headers(self) -> dict[str, str]:
        h = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": self.protocol}
        if self.token:
            h["Authorization"] = "Bearer " + self.token
        if self.session:
            h["Mcp-Session-Id"] = self.session
        return h

    async def _events(self, response: httpx.Response):
        event, data, size = "message", [], 0
        async for line in response.aiter_lines():
            size += len(line)
            if size > MAX_REPLY:
                raise ValueError("MCP event stream exceeded reply limit")
            if not line:
                if data:
                    yield event, "\n".join(data)
                event, data, size = "message", [], 0
            elif line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
        if data:
            yield event, "\n".join(data)

    @staticmethod
    def _answer(body: dict[str, Any]) -> Any:
        if "error" in body:
            error = body["error"]
            raise RuntimeError("MCP error: " + str(error.get("message", "request failed"))[:300])
        return body.get("result", {})

    async def _legacy_reader(self) -> None:
        try:
            await self._validate(self.url)
            async with self._http.stream("GET", self.url, headers=self._headers()) as r:
                if r.status_code in (401, 403):
                    raise AuthRequiredError("Sign in with mcp_authorize first")
                r.raise_for_status()
                async for kind, data in self._events(r):
                    if kind == "endpoint":
                        endpoint = urljoin(self.url, data)
                        # An SSE server cannot redirect credentials to a different origin.
                        a, b = urlsplit(endpoint), urlsplit(self.url)
                        if (a.scheme, a.netloc) != (b.scheme, b.netloc):
                            raise ValueError("MCP SSE endpoint changed origin")
                        await self._validate(endpoint)
                        self._legacy_endpoint = endpoint
                        self._endpoint_ready.set()
                    elif kind == "message":
                        body = json.loads(data)
                        future = self._pending.get(body.get("id"))
                        if future is not None and not future.done():
                            future.set_result(body)
        finally:
            self._endpoint_ready.set()
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(ConnectionError("MCP SSE stream closed"))

    async def _legacy(self, message: dict[str, Any]) -> Any:
        if self._legacy_task is None or self._legacy_task.done():
            self._endpoint_ready.clear()
            self._legacy_endpoint = ""
            self._legacy_task = asyncio.create_task(self._legacy_reader())
        await asyncio.wait_for(self._endpoint_ready.wait(), 35)
        if not self._legacy_endpoint:
            if self._legacy_task.done():
                await self._legacy_task
            raise ConnectionError("MCP SSE server did not supply an endpoint")
        request_id = message.get("id")
        future = asyncio.get_running_loop().create_future() if request_id is not None else None
        if future is not None:
            self._pending[request_id] = future
        try:
            await self._validate(self._legacy_endpoint)
            r = await self._http.post(self._legacy_endpoint, headers=self._headers(), json=message)
            if r.status_code in (401, 403):
                raise AuthRequiredError("Sign in with mcp_authorize first")
            r.raise_for_status()
            return self._answer(await asyncio.wait_for(future, 60)) if future else {}
        finally:
            self._pending.pop(request_id, None)

    async def _send(self, method: str, params: dict | None = None, *, notification: bool = False) -> Any:
        self.sequence += 1
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if not notification:
            message["id"] = self.sequence
        if params is not None:
            message["params"] = params
        if self._legacy_endpoint:
            return await self._legacy(message)
        await self._validate(self.url)
        async with self._http.stream("POST", self.url, headers=self._headers(), json=message) as r:
            if r.status_code in (401, 403):
                raise AuthRequiredError("Sign in with mcp_authorize first")
            # Legacy transport negotiation is safe only before a session exists.
            if method == "initialize" and r.status_code in (404, 405, 406):
                return await self._legacy(message)
            if r.status_code == 404 and self.session:
                self.session, self.ready = "", False
                raise ConnectionError("MCP session expired; retry the request")
            r.raise_for_status()
            self.session = r.headers.get("mcp-session-id", self.session)
            if notification or r.status_code == 202:
                return {}
            if "text/event-stream" in r.headers.get("content-type", ""):
                async for kind, data in self._events(r):
                    if kind == "message":
                        body = json.loads(data)
                        if body.get("id") == message.get("id"):
                            return self._answer(body)
                raise ConnectionError("MCP stream ended without a matching response")
            payload = bytearray()
            async for chunk in r.aiter_bytes():
                payload.extend(chunk)
                if len(payload) > MAX_REPLY:
                    raise ValueError("MCP reply exceeded limit")
            return self._answer(json.loads(payload))

    async def request(self, method: str, params: dict | None = None) -> Any:
        async with self._lock:
            if not self.ready:
                init = await self._send("initialize", {
                    "protocolVersion": self.protocol, "capabilities": {},
                    "clientInfo": {"name": "Kira", "version": "1.0"},
                })
                self.protocol = init.get("protocolVersion", self.protocol)
                await self._send("notifications/initialized", notification=True)
                self.ready = True
            return await self._send(method, params)

    async def tools(self) -> list[dict]:
        result: list[dict] = []
        cursor = None
        for _ in range(20):
            page = await self.request("tools/list", {"cursor": cursor} if cursor else {})
            result.extend(page.get("tools", []))
            cursor = page.get("nextCursor")
            if not cursor:
                return result[:1000]
        raise RuntimeError("MCP tool pagination limit reached")

    async def close(self) -> None:
        if self._legacy_task:
            self._legacy_task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await self._legacy_task
        await self._http.aclose()
