import asyncio
import itertools
import json
import logging
from typing import Any, Dict, Optional

import httpx

logger = logging.getLogger("mcp_client")

# Screenshots come back as base64 inside one JSON line; asyncio's default 64 KiB line limit is far too small.
MAX_MESSAGE_BYTES = 64 * 1024 * 1024
# Loopback connects succeed in microseconds; a refused one takes ~1-2 s on Windows unless we give up sooner.
CONNECT_TIMEOUT = 0.6


class BridgeError(RuntimeError):
    """The engine answered with a JSON-RPC error (bad arguments, missing object, ...)."""


class BridgeUnavailable(ConnectionError):
    """Nothing is listening: the editor is closed or the bridge isn't installed."""


class JsonRpcClient:
    """JSON-RPC 2.0 over HTTP (Unity bridge) or newline-delimited TCP (Blender add-on)."""

    _ids = itertools.count(1)

    def __init__(self, http_url: Optional[str] = None, socket_host: Optional[str] = None, socket_port: Optional[int] = None):
        self.http_url = http_url
        self.socket_host = socket_host
        self.socket_port = socket_port

    @staticmethod
    def _payload(method: str, params: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": next(JsonRpcClient._ids), "method": method, "params": params or {}}

    @staticmethod
    def _unwrap(data: Dict[str, Any]) -> Any:
        if "error" in data and data["error"]:
            err = data["error"]
            raise BridgeError(err.get("message", str(err)) if isinstance(err, dict) else str(err))
        return data.get("result")

    async def call_http(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = 30.0) -> Any:
        if not self.http_url:
            raise ValueError("HTTP URL not configured")
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=CONNECT_TIMEOUT)) as client:
                resp = await client.post(self.http_url, json=self._payload(method, params))
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise BridgeUnavailable(f"Nothing is listening at {self.http_url}") from e
        try:
            data = resp.json()
        except ValueError as e:
            raise BridgeError(f"Bridge returned HTTP {resp.status_code} with a non-JSON body") from e
        return self._unwrap(data)

    async def call_socket(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = 30.0) -> Any:
        if not self.socket_host or not self.socket_port:
            raise ValueError("Socket host/port not configured")
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.socket_host, self.socket_port, limit=MAX_MESSAGE_BYTES), timeout=CONNECT_TIMEOUT)
        except (OSError, asyncio.TimeoutError) as e:
            raise BridgeUnavailable(f"Nothing is listening on {self.socket_host}:{self.socket_port}") from e
        try:
            writer.write((json.dumps(self._payload(method, params)) + "\n").encode("utf-8"))
            await writer.drain()
            line = await asyncio.wait_for(reader.readline(), timeout=timeout)
            if not line:
                raise BridgeError("The bridge closed the connection without answering")
            return self._unwrap(json.loads(line.decode("utf-8")))
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
