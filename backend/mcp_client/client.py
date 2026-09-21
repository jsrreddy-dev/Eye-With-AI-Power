import asyncio
import json
import logging
import uuid
from typing import Any, Dict, Optional
import httpx
import websockets

logger = logging.getLogger("mcp_client")

class JsonRpcClient:
    """Universal JSON-RPC 2.0 Client supporting HTTP, WebSocket, and Raw Socket transports."""

    def __init__(self, http_url: Optional[str] = None, ws_url: Optional[str] = None, socket_host: Optional[str] = None, socket_port: Optional[int] = None):
        self.http_url = http_url
        self.ws_url = ws_url
        self.socket_host = socket_host
        self.socket_port = socket_port
        self._ws_conn = None
        self._seq = 0

    def _next_id(self) -> str:
        self._seq += 1
        return f"req_{self._seq}_{uuid.uuid4().hex[:6]}"

    async def call_http(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = 3.0) -> Dict[str, Any]:
        """Dispatches a JSON-RPC 2.0 request via HTTP POST."""
        if not self.http_url:
            raise ValueError("HTTP URL not configured")
        
        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": method,
            "params": params or {}
        }
        
        # Use fast connect timeout (1.0s) so disconnected ports failover instantly
        timeout_config = httpx.Timeout(timeout, connect=1.0)
        async with httpx.AsyncClient(timeout=timeout_config) as client:
            resp = await client.post(self.http_url, json=payload, headers={"Content-Type": "application/json"})
            resp.raise_for_status()
            data = resp.json()
            if "error" in data:
                raise RuntimeError(f"JSON-RPC Error: {data['error']}")
            return data.get("result", {})

    async def call_socket(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = 8.0) -> Dict[str, Any]:
        """Dispatches a JSON-RPC 2.0 request via raw TCP socket (used by Blender MCP bridge)."""
        if not self.socket_host or not self.socket_port:
            raise ValueError("Socket host/port not configured")

        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": method,
            "params": params or {}
        }
        req_bytes = (json.dumps(payload) + "\n").encode("utf-8")

        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(self.socket_host, self.socket_port),
            timeout=timeout
        )
        try:
            writer.write(req_bytes)
            await writer.drain()

            line = await asyncio.wait_for(reader.readline(), timeout=timeout)
            if not line:
                raise RuntimeError("Empty response received from socket")
            
            data = json.loads(line.decode("utf-8"))
            if "error" in data:
                raise RuntimeError(f"Socket JSON-RPC Error: {data['error']}")
            return data.get("result", {})
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def ping_http(self, timeout: float = 2.0) -> bool:
        """Pings the target HTTP endpoint to check if listening."""
        if not self.http_url:
            return False
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.get(self.http_url)
                return resp.status_code in [200, 404, 405]
        except Exception:
            return False

    async def ping_socket(self, timeout: float = 2.0) -> bool:
        """Pings the target socket endpoint to check if port is open."""
        if not self.socket_host or not self.socket_port:
            return False
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_connection(self.socket_host, self.socket_port),
                timeout=timeout
            )
            writer.close()
            await writer.wait_closed()
            return True
        except Exception:
            return False
