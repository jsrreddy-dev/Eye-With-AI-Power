"""Clients against fake Unity (HTTP) and Blender (TCP) bridges speaking the same JSON-RPC as the real ones."""
import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend.mcp_client.blender_bridge import BlenderBridge
from backend.mcp_client.client import BridgeError, BridgeUnavailable, JsonRpcClient
from backend.mcp_client.unity_bridge import UnityBridge


def _answer(req):
    if req["method"] == "ping":
        return {"result": {"status": "connected", "unityVersion": "6000.7.0f1", "projectName": "Fake", "bridgeVersion": "x",
                           "blender_version": "4.5", "bridge_version": "x"}}
    if req["method"] == "echo":
        return {"result": req["params"]}
    if req["method"] == "big":
        return {"result": {"imageBase64": "A" * 300_000}}
    return {"error": {"code": -32601, "message": f"Unknown method '{req['method']}'"}}


class _UnityHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        body = json.dumps({"jsonrpc": "2.0", "id": req["id"], **_answer(req)}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def fake_unity():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _UnityHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()


def test_http_client_results_and_errors(fake_unity):
    c = JsonRpcClient(http_url=f"http://127.0.0.1:{fake_unity}/mcp")

    async def go():
        assert await c.call_http("echo", {"a": 1}) == {"a": 1}
        with pytest.raises(BridgeError, match="Unknown method"):
            await c.call_http("nope")
    asyncio.run(go())


def test_unavailable_is_distinct_from_errors():
    async def go():
        with pytest.raises(BridgeUnavailable):
            await JsonRpcClient(http_url="http://127.0.0.1:1/mcp").call_http("ping")
        with pytest.raises(BridgeUnavailable):
            await JsonRpcClient(socket_host="127.0.0.1", socket_port=1).call_socket("ping")
    asyncio.run(go())


def test_unity_bridge_finds_port_and_reconnects(fake_unity, monkeypatch):
    import backend.mcp_client.unity_bridge as ub
    monkeypatch.setattr(ub, "DEFAULT_UNITY_PORTS", [fake_unity])
    monkeypatch.setattr(UnityBridge, "discover_editors", staticmethod(lambda: []))
    bridge = UnityBridge(port=1)  # wrong port: call() must rediscover

    async def go():
        assert await bridge.call("echo", {"x": 2}) == {"x": 2}
        assert bridge.port == fake_unity and bridge.info["projectName"] == "Fake"
    asyncio.run(go())


def test_unity_bridge_reports_clear_error_when_nothing_runs(monkeypatch):
    import backend.mcp_client.unity_bridge as ub
    monkeypatch.setattr(ub, "DEFAULT_UNITY_PORTS", [1])
    monkeypatch.setattr(UnityBridge, "discover_editors", staticmethod(lambda: []))

    async def go():
        with pytest.raises(BridgeUnavailable, match="Unity is not connected"):
            await UnityBridge(port=1).call("ping")
    asyncio.run(go())


def test_blender_socket_client_handles_large_replies(monkeypatch):
    async def go():
        async def handle(reader, writer):
            while line := await reader.readline():
                req = json.loads(line)
                writer.write((json.dumps({"jsonrpc": "2.0", "id": req["id"], **_answer(req)}) + "\n").encode())
                await writer.drain()
            writer.close()

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        import backend.mcp_client.blender_bridge as bb
        monkeypatch.setattr(bb, "BLENDER_PORTS", [port])
        monkeypatch.setattr(BlenderBridge, "discover_instances", staticmethod(lambda: []))
        b = BlenderBridge(port=1)
        assert await b.connect() and b.port == port
        assert len((await b.call("big"))["imageBase64"]) == 300_000  # bigger than asyncio's default 64 KiB line limit
        with pytest.raises(BridgeError):
            await b.call("nope")
        server.close()
    asyncio.run(go())


def test_project_version_reads_projectversion_txt(tmp_path):
    from backend.mcp_client.unity_bridge import project_version
    (tmp_path / "ProjectSettings").mkdir()
    (tmp_path / "ProjectSettings" / "ProjectVersion.txt").write_text(
        "m_EditorVersion: 6000.7.0f1\nm_EditorVersionWithRevision: 6000.7.0f1 (abc)\n")
    assert project_version(str(tmp_path)) == "6000.7.0f1"
    assert project_version(str(tmp_path / "missing")) is None
