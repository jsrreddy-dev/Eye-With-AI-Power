"""The agent loop with a scripted model and fake engines: what runs, what's reported, and how it stops."""
import asyncio
import json

import pytest

from backend.agent import planner as planner_mod
from backend.agent.planner import AgenticPlanner
from backend.config import settings_manager
from backend.mcp_client.client import BridgeError


class FakeEngine:
    def __init__(self, connected=True, fail=()):
        self.connected, self.fail, self.calls = connected, set(fail), []
        self.info = {"unityVersion": "6000.7.0f1", "projectName": "Fake", "blender_version": "4.5"}

    async def connect(self):
        return self.connected

    async def call(self, method, params=None, timeout=45):
        self.calls.append((method, params))
        if method in self.fail:
            raise BridgeError(f"{method} exploded")
        if method == "Unity_ReadConsoleLogs":
            return {"logs": [], "compileErrors": [], "lastId": 5}
        if method == "Unity_CaptureActiveView":
            return {"success": True, "imageBase64": "QUJD", "mimeType": "image/jpeg"}
        return {"success": True, "message": f"{method} ok"}


def scripted(turns, seen=None):
    """A fake provider: each call returns the next scripted turn."""
    it = iter(turns)

    async def complete(system, messages, tools, provider=None):
        if seen is not None:
            seen.append({"messages": [dict(m) for m in messages], "tools": [t["name"] for t in tools]})
        text, calls = next(it)
        return {"text": text, "tool_calls": [{"id": f"c{i}", "name": n, "args": a} for i, (n, a) in enumerate(calls)],
                "raw": None, "stop": "tool_use" if calls else "end_turn", "model": "fake"}
    return complete


@pytest.fixture(autouse=True)
def quiet_artifacts(monkeypatch, tmp_path):
    monkeypatch.setattr(planner_mod.artifact_generator, "write_run", lambda *a, **k: None)
    monkeypatch.setattr(planner_mod.artifact_generator, "write_checklist", lambda *a, **k: None)
    settings_manager.settings["agent"].update(max_steps=25, allow_code_execution=False, use_vision=True)


def run(agent, goal="do it"):
    events = []
    agent.subscribe(events.append)
    result = asyncio.run(agent.run_loop(goal))
    return result, events


def test_tool_calls_run_and_results_feed_back(monkeypatch):
    seen = []
    monkeypatch.setattr(planner_mod.provider_manager, "complete", scripted([
        ("Looking first.", [("Unity_GetHierarchy", {}), ("eye_update_plan", {"steps": [{"title": "Add cube", "status": "in_progress"}]})]),
        ("", [("Unity_CreateGameObject", {"name": "Box", "primitiveType": "Cube"}), ("Unity_CaptureActiveView", {})]),
        ("Added a cube named Box.", []),
    ], seen))
    unity = FakeEngine()
    agent = AgenticPlanner(unity, FakeEngine(connected=False))
    result, events = run(agent)

    assert result["success"] and result["outcome"] == "completed" and result["summary"] == "Added a cube named Box."
    assert [c[0] for c in unity.calls if c[0] not in ("Unity_ReadConsoleLogs", "Unity_MarkUndoPoint")] == ["Unity_GetHierarchy", "Unity_CreateGameObject", "Unity_CaptureActiveView"]
    assert unity.calls[-1] == ("Unity_ReadConsoleLogs", {"sinceId": 5, "errorsOnly": True, "limit": 20})  # final console check
    assert agent.steps == [{"id": 1, "task": "Add cube", "status": "IN_PROGRESS"}]
    tool_msg = seen[2]["messages"][-1]
    capture = next(r for r in tool_msg["results"] if r["name"] == "Unity_CaptureActiveView")
    assert capture["images"] == [{"mime": "image/jpeg", "data": "QUJD"}] and "QUJD" not in capture["content"]
    assert not any(t.startswith("blender_") for t in seen[0]["tools"])  # Blender isn't connected
    kinds = [e["event"] for e in events]
    assert kinds[0] == "AGENT_STARTED" and kinds[-1] == "AGENT_COMPLETED" and "PLAN_UPDATED" in kinds


def test_failures_are_reported_not_hidden(monkeypatch):
    seen = []
    monkeypatch.setattr(planner_mod.provider_manager, "complete", scripted([
        ("", [("Unity_DeleteObject", {"target": "X"}), ("blender_get_scene", {}), ("Unity_CreateScript", {"path": "a", "contents": "b"})]),
        ("Couldn't do it.", []),
    ], seen))
    agent = AgenticPlanner(FakeEngine(fail={"Unity_DeleteObject"}), FakeEngine(connected=False))
    result, events = run(agent)

    assert not result["success"] and result["failed_calls"] == 3
    results = {r["name"]: r for r in seen[1]["messages"][-1]["results"]}
    assert results["Unity_DeleteObject"]["is_error"] and "exploded" in results["Unity_DeleteObject"]["content"]
    assert "isn't available" in results["blender_get_scene"]["content"]
    assert "isn't available" in results["Unity_CreateScript"]["content"]  # code tools are off by default
    assert all(e.get("status") != "SUCCESS" for e in events if e["event"] == "STEP_COMPLETED")
    assert not any(json.dumps(e).count("simulated") for e in events)


def test_code_tools_need_opt_in(monkeypatch):
    settings_manager.settings["agent"]["allow_code_execution"] = True
    seen = []
    monkeypatch.setattr(planner_mod.provider_manager, "complete", scripted([("ok", [])], seen))
    run(AgenticPlanner(FakeEngine(), FakeEngine()))
    assert {"Unity_CreateScript", "blender_run_python"} <= set(seen[0]["tools"])


def test_step_limit(monkeypatch):
    settings_manager.settings["agent"]["max_steps"] = 3
    monkeypatch.setattr(planner_mod.provider_manager, "complete", scripted([("", [("Unity_GetHierarchy", {})])] * 3))
    result, _ = run(AgenticPlanner(FakeEngine(), FakeEngine(connected=False)))
    assert result["outcome"] == "step_limit" and "3 steps" in result["summary"]


def test_provider_errors_end_the_run_cleanly(monkeypatch):
    from backend.providers.manager import ProviderError

    async def broken(*a, **k):
        raise ProviderError("Anthropic Claude needs an API key.")
    monkeypatch.setattr(planner_mod.provider_manager, "complete", broken)
    agent = AgenticPlanner(FakeEngine(), FakeEngine(connected=False))
    result, events = run(agent)
    assert result["outcome"] == "error" and events[-1]["event"] == "AGENT_ERROR"
    assert "API key" in events[-1]["error"] and not agent.is_running


def test_stop_cancels_a_running_turn(monkeypatch):
    async def slow(*a, **k):
        await asyncio.sleep(30)
    monkeypatch.setattr(planner_mod.provider_manager, "complete", slow)

    async def go():
        agent = AgenticPlanner(FakeEngine(), FakeEngine(connected=False))
        events = []
        agent.subscribe(events.append)
        assert agent.start("slow goal")
        assert not agent.start("second goal")  # one run at a time
        await asyncio.sleep(0.2)
        agent.stop()
        for _ in range(50):
            if not agent.is_running:
                break
            await asyncio.sleep(0.02)
        return agent, events
    agent, events = asyncio.run(go())
    assert not agent.is_running and events[-1]["event"] == "AGENT_CANCELLED"


def test_follow_up_runs_see_earlier_goals(monkeypatch):
    seen = []
    monkeypatch.setattr(planner_mod.provider_manager, "complete", scripted([("Made a cube.", []), ("Made it red.", [])], seen))
    agent = AgenticPlanner(FakeEngine(), FakeEngine(connected=False))
    run(agent, "make a cube")
    asyncio.run(agent.run_loop("now make it red"))
    first_user = seen[1]["messages"][0]["text"]
    assert "make a cube → Made a cube." in first_user and first_user.endswith("Goal: now make it red")


def test_gemini_json_string_objects_are_decoded(monkeypatch):
    monkeypatch.setattr(planner_mod.provider_manager, "complete", scripted([
        ("", [("Unity_ModifyComponent", {"target": "A", "componentType": "Rigidbody", "properties": '{"mass": 2}'})]), ("done", [])]))
    unity = FakeEngine()
    run(AgenticPlanner(unity, FakeEngine(connected=False)))
    assert ("Unity_ModifyComponent", {"target": "A", "componentType": "Rigidbody", "properties": {"mass": 2}}) in unity.calls


def test_blender_to_unity_exports_into_assets_imports_and_places(monkeypatch):
    unity, blender = FakeEngine(), FakeEngine()

    async def unity_call(method, params=None, timeout=45):
        unity.calls.append((method, params))
        if method == "Unity_GetProjectVersion":
            return {"projectPath": "C:/Proj"}
        return {"success": True, "name": "Chair", "path": "Chair"}
    unity.call = unity_call
    agent = AgenticPlanner(unity, blender)
    out = asyncio.run(agent._blender_to_unity({"name": "Ch/air", "objects": ["Chair"], "position": [1, 0, 0]}))
    assert out["asset"] == "Assets/Models/FromBlender/Ch_air.fbx"
    method, export = blender.calls[0]
    assert method == "blender_export_asset" and export["objects"] == ["Chair"]
    assert export["filepath"].replace("\\", "/") == "C:/Proj/Assets/Models/FromBlender/Ch_air.fbx"
    names = [m for m, _ in unity.calls]
    assert names == ["Unity_GetProjectVersion", "Unity_RefreshAssets", "Unity_CreateGameObject"]
    assert unity.calls[-1][1] == {"asset": out["asset"], "name": "Ch_air", "position": [1, 0, 0]}
    with pytest.raises(ValueError):
        asyncio.run(agent._blender_to_unity({"name": "x", "folder": "../outside"}))
    out = asyncio.run(agent._blender_to_unity({"name": r"a\b", "folder": "Assets/Props", "place": False}))
    assert out["asset"] == "Assets/Props/a_b.fbx" and unity.calls[-1][0] == "Unity_RefreshAssets"


def test_handoff_tool_needs_both_engines():
    from backend.agent.tools import available_tools
    has = lambda u, b: "eye_blender_to_unity" in [t["name"] for t in available_tools(u, b, False)]
    assert has(True, True) and not has(True, False) and not has(False, True)


def test_attached_images_reach_the_model(monkeypatch):
    seen = []
    monkeypatch.setattr(planner_mod.provider_manager, "complete", scripted([("Looks like a chair.", [])], seen))
    agent = AgenticPlanner(FakeEngine(), FakeEngine(connected=False))
    img = {"mime": "image/png", "data": "iVBORw0KGgo="}
    result = asyncio.run(agent.run_loop("build this", images=[img]))
    assert result["success"]
    first = seen[0]["messages"][0]
    assert first["images"] == [img] and "1 reference image" in first["text"]


def test_unity_undo_point_offered_only_after_unity_changes(monkeypatch):
    class UndoEngine(FakeEngine):
        async def call(self, method, params=None, timeout=45):
            if method == "Unity_MarkUndoPoint":
                self.calls.append((method, params))
                return {"success": True, "group": 42, "scene": "Assets/Scenes/A.unity"}
            return await super().call(method, params, timeout)

    monkeypatch.setattr(planner_mod.provider_manager, "complete", scripted(
        [("", [("Unity_CreateGameObject", {"name": "Box"})]), ("Done.", [])]))
    result, _ = run(AgenticPlanner(UndoEngine(), FakeEngine(connected=False)))
    assert result["unity_undo"] == {"group": 42, "scene": "Assets/Scenes/A.unity"}

    monkeypatch.setattr(planner_mod.provider_manager, "complete", scripted(
        [("", [("Unity_GetHierarchy", {})]), ("Looked.", [])]))
    result, _ = run(AgenticPlanner(UndoEngine(), FakeEngine(connected=False)))
    assert result["unity_undo"] is None  # nothing changed, nothing to undo


def unity_project(tmp_path, monkeypatch, source=b"class A\r\n{\r\n    int x = 1\r\n}\r\n"):
    from backend.agent import scripts
    monkeypatch.setattr(scripts, "BACKUP_DIR", tmp_path / "backups")
    file = tmp_path / "Proj" / "Assets" / "A.cs"
    file.parent.mkdir(parents=True)
    file.write_bytes(source)
    unity = FakeEngine()
    unity.info["projectPath"] = str(tmp_path / "Proj")
    settings_manager.settings["agent"]["allow_code_execution"] = True
    return unity, file


def test_edit_script_changes_one_place_and_keeps_a_backup(monkeypatch, tmp_path):
    unity, file = unity_project(tmp_path, monkeypatch)
    before = file.read_bytes()
    monkeypatch.setattr(planner_mod.provider_manager, "complete", scripted([
        ("", [("eye_read_script", {"path": r"Assets\A.cs"})]),
        ("", [("eye_edit_script", {"path": "Assets/A.cs", "old_text": "{\n    int x = 1\n", "new_text": "{\n    int x = 1;\n"})]),
        ("Fixed.", [])]))
    result, _ = run(AgenticPlanner(unity, FakeEngine(connected=False)))
    assert result["success"] and file.read_bytes() == before.replace(b"x = 1", b"x = 1;")  # CRLF kept
    assert [b.read_bytes() for b in (tmp_path / "backups").iterdir()] == [before]
    assert ("Unity_RefreshAssets", {}) in unity.calls


def test_scripts_stay_inside_assets_and_edits_must_be_unambiguous(monkeypatch, tmp_path):
    from backend.agent import scripts
    unity, file = unity_project(tmp_path, monkeypatch, b"a b a")
    (tmp_path / "Proj" / "secret.cs").write_text("no")
    for bad in ("secret.cs", "Assets/../secret.cs", str(tmp_path / "Proj" / "secret.cs"), "Assets/none.cs", ""):
        with pytest.raises(ValueError):
            scripts.resolve(unity.info["projectPath"], bad)
    for old in ("a", "zzz", ""):
        with pytest.raises(ValueError):
            scripts.edit(file, old, "x")
    assert file.read_bytes() == b"a b a"
    file.write_text("\n".join(f"line {i} " + "x" * 90 for i in range(400)))
    first = scripts.read(file)
    assert scripts.read(file, first["next_start_line"])["contents"].startswith(f"line {first['next_start_line'] - 1} ")


def test_overwriting_an_unread_script_is_refused(monkeypatch, tmp_path):
    unity, _ = unity_project(tmp_path, monkeypatch)
    overwrite = ("Unity_CreateScript", {"path": "Assets/A.cs", "contents": "class A {}", "overwrite": True})
    monkeypatch.setattr(planner_mod.provider_manager, "complete", scripted([
        ("", [overwrite]), ("", [("eye_read_script", {"path": "Assets/A.cs"})]), ("", [overwrite]), ("Done.", [])]))
    result, _ = run(AgenticPlanner(unity, FakeEngine(connected=False)))
    assert [e["status"] for e in result["execution_log"]] == ["FAILED", "SUCCESS", "SUCCESS"]
    assert sum(c[0] == "Unity_CreateScript" for c in unity.calls) == 1
