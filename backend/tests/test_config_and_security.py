import json

import pytest
from fastapi.testclient import TestClient

from backend.config import SettingsManager
from backend.main import app


@pytest.fixture
def client():
    return TestClient(app, base_url="http://127.0.0.1:8000")


def test_keys_never_reach_the_ui(tmp_path):
    s = SettingsManager(tmp_path / "p.json")
    s.update_provider("anthropic", {"api_key": "sk-ant-secret-1234"})
    public = s.get_public_settings()["providers"]["anthropic"]
    assert "api_key" not in public
    assert public["has_key"] and public["api_key_masked"].endswith("1234")
    assert "sk-ant-secret" not in json.dumps(s.get_public_settings())


def test_masked_key_echoed_back_is_ignored(tmp_path):
    s = SettingsManager(tmp_path / "p.json")
    s.update_provider("openai", {"api_key": "sk-real-abcdef"})
    s.update_provider("openai", {"api_key": "••••cdef"})
    assert s.settings["providers"]["openai"]["api_key"] == "sk-real-abcdef"


def test_saved_settings_migrate(tmp_path):
    f = tmp_path / "p.json"
    f.write_text(json.dumps({"active_provider": "opencode", "providers": {
        "anthropic": {"api_key": "k", "model": "claude-3-7-sonnet-20250219"},
        "opencode": {"api_key": ""}}}))
    s = SettingsManager(f)
    assert s.settings["active_provider"] == "offline"
    assert s.settings["providers"]["anthropic"]["model"] == "claude-opus-5-5"
    assert s.settings["providers"]["anthropic"]["api_key"] == "k"


def test_save_is_atomic_and_reloads(tmp_path):
    f = tmp_path / "p.json"
    s = SettingsManager(f)
    s.update_section("agent", {"max_steps": 7})
    assert SettingsManager(f).settings["agent"]["max_steps"] == 7
    assert not f.with_suffix(".json.tmp").exists()


def test_local_requests_allowed(client):
    assert client.get("/api/settings").status_code == 200
    assert client.get("/api/settings", headers={"Origin": "http://localhost:5173"}).status_code == 200


@pytest.mark.parametrize("headers", [
    {"Host": "evil.example"},                       # DNS rebinding
    {"Origin": "https://evil.example"},             # another website in the user's browser
    {"Origin": "null"},                             # sandboxed iframe / file page
])
def test_foreign_requests_refused(client, headers):
    assert client.get("/api/settings", headers=headers).status_code == 403


def test_foreign_websocket_refused(client):
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/ws/agent", headers={"Origin": "https://evil.example"}) as ws:
            ws.receive_json()
    assert exc.value.code == 4403


def test_settings_validation(client):
    assert client.post("/api/settings/agent", json={"max_steps": 500}).json()["agent"]["max_steps"] == 100
    assert client.post("/api/settings/agent", json={"allow_code_execution": "yes"}).status_code == 400
    assert client.post("/api/settings/agent", json={"nope": 1}).status_code == 400
    assert client.post("/api/settings/engines", json={}).status_code == 404


def test_unknown_provider_is_404(client):
    assert client.post("/api/providers/active", json={"provider_id": "nope"}).status_code == 404
    assert client.post("/api/providers/update", json={"provider_id": "nope", "model": "x"}).status_code == 404


def test_agent_goal_validation(client):
    assert client.post("/api/agent/run", json={"goal": ""}).status_code == 422


def test_unity_install_rejects_non_projects(client, tmp_path):
    r = client.post("/api/wizard/unity/install", json={"project_path": str(tmp_path)})
    assert r.status_code == 400 and "not a Unity project" in r.json()["detail"]


def test_unity_install_copies_bridge(client, tmp_path):
    (tmp_path / "Assets").mkdir()
    (tmp_path / "ProjectSettings").mkdir()
    r = client.post("/api/wizard/unity/install", json={"project_path": str(tmp_path)})
    assert r.status_code == 200, r.text
    installed = tmp_path / "Assets" / "Editor" / "EyeMCPBridge.cs"
    assert installed.exists() and "BridgeVersion" in installed.read_text(encoding="utf-8")
    # second install updates in place, even if the user moved the file
    moved = tmp_path / "Assets" / "Plugins" / "EyeMCPBridge.cs"
    moved.parent.mkdir()
    installed.rename(moved)
    r = client.post("/api/wizard/unity/install", json={"project_path": str(tmp_path / "Assets")})
    assert r.json()["exported_to"] == str(moved) and not installed.exists()


def test_run_request_validates_images():
    from pydantic import ValidationError
    from backend.main import AgentGoalRequest
    ok = AgentGoalRequest(goal="x", images=[{"mime": "image/png", "data": "iVBORw0KGgo="}])
    assert ok.images[0].mime == "image/png"
    for bad in ({"mime": "text/html", "data": "iVBORw0KGgo="}, {"mime": "image/png", "data": "not base64!!"}):
        with pytest.raises(ValidationError):
            AgentGoalRequest(goal="x", images=[bad])
    with pytest.raises(ValidationError):
        AgentGoalRequest(goal="x", images=[{"mime": "image/png", "data": "iVBORw0KGgo="}] * 5)
