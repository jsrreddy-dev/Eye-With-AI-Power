import asyncio
import base64
import binascii
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from .agent.artifacts import artifact_generator
from .agent.planner import AgenticPlanner
from .config import settings_manager
from .mcp_client.blender_bridge import BlenderBridge
from .mcp_client.unity_bridge import CURRENT_BRIDGE_VERSION, UnityBridge, project_version
from .providers.manager import provider_manager
from .security import LocalOnlyMiddleware
from .watcher.capture import CaptureError, capture_engine
from .watcher.detector import event_detector

APP_VERSION = "2.1.0"
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("eye_main")

unity_bridge = UnityBridge(port=settings_manager.settings["engines"].get("unity_port", 8080))
blender_bridge = BlenderBridge(port=settings_manager.settings["engines"].get("blender_port", 9876))
agent_planner = AgenticPlanner(unity_bridge, blender_bridge)

watcher_clients: List[WebSocket] = []
agent_queues: Dict[WebSocket, asyncio.Queue] = {}  # one queue per socket keeps events in order

active_capture_state: Dict[str, Any] = {
    "is_running": False,
    "target_hwnd": None,
    "target_title": "Primary display",
    "roi": None,  # in the window's own pixels
    "last_error": None,
}


# ------------------------------------------------------------------ watcher

async def _broadcast_watcher(payload: Dict[str, Any]):
    for ws in list(watcher_clients):
        try:
            await ws.send_json(payload)
        except Exception:
            if ws in watcher_clients:
                watcher_clients.remove(ws)


async def _engine_events(state: Dict[str, Any]):
    """Real console errors and play-mode changes from Unity, for the watcher timeline."""
    cfg = settings_manager.settings["watcher"]
    if not (cfg.get("console_red_alert") or cfg.get("play_mode_detection")):
        return
    try:
        info = await unity_bridge.client.call_http("ping", timeout=2)
        logs = await unity_bridge.client.call_http(
            "Unity_ReadConsoleLogs", {"sinceId": state.get("console_id") or 0, "errorsOnly": True, "limit": 10}, timeout=3)
    except Exception:
        state.clear()  # disconnected: start fresh when it comes back
        return
    if "console_id" not in state:  # first contact: don't replay old errors
        state.update(console_id=logs.get("lastId", 0), playing=info.get("isPlaying"))
        return
    events = []
    if cfg.get("console_red_alert"):
        for e in logs.get("logs", []):
            events.append(event_detector.add_event("CONSOLE_ERROR", str(e.get("message", ""))[:300], severity=e.get("type")))
    state["console_id"] = logs.get("lastId", state["console_id"])
    if cfg.get("play_mode_detection") and info.get("isPlaying") != state.get("playing"):
        state["playing"] = info.get("isPlaying")
        events.append(event_detector.add_event("PLAY_MODE", "Unity entered Play mode" if info.get("isPlaying") else "Unity left Play mode"))
    for ev in events:
        await _broadcast_watcher({"type": "EVENT", "event": ev})


async def watcher_stream_loop():
    engine_state: Dict[str, Any] = {}
    last_engine_poll = 0.0
    loop = asyncio.get_running_loop()
    while True:
        try:
            if not active_capture_state["is_running"] or not watcher_clients:
                await asyncio.sleep(0.3)
                continue
            cfg = settings_manager.settings["watcher"]
            event_detector.diff_threshold = float(cfg.get("diff_threshold", 4.0))
            interval = 1.0 / min(10.0, max(0.5, float(cfg.get("fps", 2.0))))
            started = loop.time()
            try:
                frame = await asyncio.to_thread(capture_engine.capture_frame, active_capture_state["target_hwnd"],
                                                active_capture_state["roi"], 1280, 70)
                active_capture_state["last_error"] = None
            except CaptureError as e:
                if active_capture_state["last_error"] != str(e):
                    active_capture_state["last_error"] = str(e)
                    await _broadcast_watcher({"type": "ERROR", "message": str(e)})
                await asyncio.sleep(1.0)
                continue
            result = event_detector.process_frame(frame)
            await _broadcast_watcher({
                "type": "FRAME", "is_running": True,
                "target_hwnd": active_capture_state["target_hwnd"], "target_title": active_capture_state["target_title"],
                "width": frame["width"], "height": frame["height"],
                "source_width": frame["source_width"], "source_height": frame["source_height"],
                "roi": active_capture_state["roi"], "image": frame["base64"],
                "diff_pct": result["diff_pct"], "event": result["event"],
            })
            if loop.time() - last_engine_poll > 2.0:
                last_engine_poll = loop.time()
                await _engine_events(engine_state)
            await asyncio.sleep(max(0.05, interval - (loop.time() - started)))
        except asyncio.CancelledError:
            break
        except Exception:
            logger.exception("Watcher loop error")
            await asyncio.sleep(1.0)


async def _set_watching(running: bool):
    active_capture_state["is_running"] = running
    await _broadcast_watcher({"type": "STATUS", **_watcher_status()})


def _watcher_status() -> Dict[str, Any]:
    return {k: active_capture_state[k] for k in ("is_running", "target_hwnd", "target_title", "roi", "last_error")}


def _select_window(hwnd: Optional[int], title: Optional[str]):
    active_capture_state["target_hwnd"] = int(hwnd) if hwnd else None
    active_capture_state["target_title"] = (title or "Selected window") if hwnd else "Primary display"
    active_capture_state["roi"] = None  # a region only makes sense for the window it was drawn on
    event_detector.reset()


def _set_roi(roi: Optional[Dict[str, Any]]):
    if roi is None:
        active_capture_state["roi"] = None
        return
    try:
        clean = {k: int(roi[k]) for k in ("left", "top", "width", "height")}
    except (KeyError, TypeError, ValueError):
        raise ValueError("roi needs integer left, top, width and height")
    if clean["width"] < 4 or clean["height"] < 4:
        raise ValueError("The region is too small")
    active_capture_state["roi"] = clean
    event_detector.reset()


# ------------------------------------------------------------------ agent events

def on_agent_event(event: Dict[str, Any]):
    for q in agent_queues.values():
        q.put_nowait(event)


agent_planner.subscribe(on_agent_event)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    task = asyncio.create_task(watcher_stream_loop())
    yield
    task.cancel()
    agent_planner.stop()


app = FastAPI(title="Eye With AI Power", version=APP_VERSION, lifespan=lifespan)
# The API can drive engines and write files: only this computer may call it (no CORS, no remote hosts).
app.add_middleware(LocalOnlyMiddleware)


# ------------------------------------------------------------------ health & settings

@app.get("/api/health")
async def get_health():
    unity, blender = await asyncio.gather(unity_bridge.check_health(), blender_bridge.check_health())
    active = settings_manager.active_provider()
    return {
        "status": "online", "version": APP_VERSION,
        "unity": unity, "blender": blender,
        "provider": {"id": active["id"], "name": active.get("name"), "model": active.get("model"),
                     "ready": active.get("type") == "offline" or not active.get("needs_key") or bool(active.get("api_key"))},
        "agent": {"is_running": agent_planner.is_running, "goal": agent_planner.current_goal},
        "watcher": _watcher_status(),
    }


@app.get("/api/settings")
def get_settings():
    return settings_manager.get_public_settings()


_SETTING_LIMITS = {
    "agent": {"max_steps": (int, 1, 100), "allow_code_execution": (bool,), "use_vision": (bool,)},
    "watcher": {"fps": (float, 0.5, 10.0), "diff_threshold": (float, 0.5, 50.0),
                "console_red_alert": (bool,), "play_mode_detection": (bool,)},
}


@app.post("/api/settings/{section}")
def update_settings(section: str, updates: Dict[str, Any]):
    limits = _SETTING_LIMITS.get(section)
    if limits is None:
        raise HTTPException(404, f"Unknown settings section '{section}'")
    clean = {}
    for key, value in updates.items():
        rule = limits.get(key)
        if rule is None:
            raise HTTPException(400, f"Unknown setting '{key}'")
        kind = rule[0]
        if kind is bool:
            if not isinstance(value, bool):
                raise HTTPException(400, f"'{key}' must be true or false")
            clean[key] = value
        else:
            try:
                clean[key] = min(rule[2], max(rule[1], kind(value)))
            except (TypeError, ValueError):
                raise HTTPException(400, f"'{key}' must be a number")
    settings_manager.update_section(section, clean)
    return settings_manager.get_public_settings()


# ------------------------------------------------------------------ providers

@app.get("/api/providers")
def get_providers():
    return settings_manager.get_public_settings()


class ProviderUpdateRequest(BaseModel):
    provider_id: str
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    model: Optional[str] = None


@app.post("/api/providers/update")
def update_provider(req: ProviderUpdateRequest):
    if req.provider_id not in settings_manager.settings["providers"]:
        raise HTTPException(404, f"Unknown provider '{req.provider_id}'")
    settings_manager.update_provider(req.provider_id, req.model_dump(exclude={"provider_id"}, exclude_none=True))
    return {"success": True, "settings": settings_manager.get_public_settings()}


class SetActiveProviderRequest(BaseModel):
    provider_id: str


@app.post("/api/providers/active")
def set_active_provider(req: SetActiveProviderRequest):
    if not settings_manager.set_active_provider(req.provider_id):
        raise HTTPException(404, f"Unknown provider '{req.provider_id}'")
    return {"success": True, "active_provider": req.provider_id}


@app.get("/api/providers/{provider_id}/models")
async def get_provider_models(provider_id: str):
    if provider_id not in settings_manager.settings["providers"]:
        raise HTTPException(404, f"Unknown provider '{provider_id}'")
    return {"provider_id": provider_id, "models": await provider_manager.list_models(provider_id)}


class SetModelRequest(BaseModel):
    provider_id: str
    model: str


@app.post("/api/providers/set-model")
def set_provider_model(req: SetModelRequest):
    if req.provider_id not in settings_manager.settings["providers"]:
        raise HTTPException(404, f"Unknown provider '{req.provider_id}'")
    settings_manager.set_provider_model(req.provider_id, req.model)
    return {"success": True, "provider_id": req.provider_id, "model": req.model}


@app.post("/api/providers/test/{provider_id}")
async def test_provider(provider_id: str):
    return await provider_manager.test_connection(provider_id)


# ------------------------------------------------------------------ setup wizard

@app.get("/api/wizard/unity/projects")
async def unity_projects():
    hub = await asyncio.to_thread(UnityBridge.hub_projects)
    open_now = [e["project_path"] for e in UnityBridge._editor_processes() if e.get("project_path")]
    open_paths = {p.lower() for p in open_now}
    known = {p["path"].lower() for p in hub}
    extra = {p.lower(): p for p in open_now + settings_manager.settings["engines"]["recent_unity_projects"]}  # Hub may not list them
    recent = [{"title": Path(p).name, "path": p, "version": project_version(p), **UnityBridge.bridge_status(p)}
              for key, p in extra.items() if key not in known and Path(p).is_dir()]
    projects = [{**p, "is_open": p["path"].lower() in open_paths} for p in recent + hub]
    return {"projects": projects, "editors": UnityBridge.installed_editors(), "bridge_version": CURRENT_BRIDGE_VERSION}


class UnityInstallRequest(BaseModel):
    project_path: str = Field(min_length=1, max_length=1000)


@app.post("/api/wizard/unity/install")
def install_unity_bridge(req: UnityInstallRequest):
    try:
        result = unity_bridge.install_bridge(req.project_path)
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e))
    settings_manager.remember_unity_project(str(Path(result["exported_to"]).parents[2]))
    return result


@app.post("/api/wizard/blender/install")
def install_blender_addon():
    try:
        return blender_bridge.install_addon()
    except (FileNotFoundError, OSError) as e:
        raise HTTPException(400, str(e))


class ExportRequest(BaseModel):
    target_folder: str = Field(min_length=1, max_length=1000)


@app.post("/api/wizard/blender/export")
def export_blender_addon(req: ExportRequest):
    try:
        return blender_bridge.export_addon_script(req.target_folder)
    except OSError as e:
        raise HTTPException(400, str(e))


@app.post("/api/wizard/test-unity")
async def test_unity():
    return await unity_bridge.test_bridge()


@app.post("/api/wizard/test-blender")
async def test_blender():
    return await blender_bridge.test_bridge()


# ------------------------------------------------------------------ watcher

@app.get("/api/watcher/windows")
async def list_open_windows():
    return await asyncio.to_thread(capture_engine.get_open_windows)


@app.get("/api/watcher/status")
def get_watcher_status():
    return _watcher_status()


@app.post("/api/watcher/start")
async def start_watcher():
    await _set_watching(True)
    return {"success": True, "is_running": True}


@app.post("/api/watcher/stop")
async def stop_watcher():
    await _set_watching(False)
    return {"success": True, "is_running": False}


class SelectWindowRequest(BaseModel):
    hwnd: Optional[int] = None
    title: Optional[str] = None


@app.post("/api/watcher/select-window")
async def select_target_window(req: SelectWindowRequest):
    _select_window(req.hwnd, req.title)
    await _set_watching(True)
    return {"success": True, **_watcher_status()}


@app.get("/api/watcher/events")
def get_watcher_events():
    return {"events": event_detector.event_history}


# ------------------------------------------------------------------ agent

class GoalImage(BaseModel):
    mime: Literal["image/png", "image/jpeg", "image/webp", "image/gif"]
    data: str = Field(min_length=8, max_length=8_000_000)  # base64, ~6 MB image

    @field_validator("data")
    @classmethod
    def _base64(cls, v: str) -> str:
        try:
            base64.b64decode(v, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("image data must be base64")
        return v


class AgentGoalRequest(BaseModel):
    goal: str = Field(min_length=1, max_length=4000)
    images: List[GoalImage] = Field(default_factory=list, max_length=4)


@app.post("/api/agent/run")
async def run_agent(req: AgentGoalRequest):
    if not agent_planner.start(req.goal.strip(), [i.model_dump() for i in req.images]):
        raise HTTPException(409, "The agent is already working on something. Stop it first.")
    return {"success": True, "goal": req.goal}


class UndoRequest(BaseModel):
    group: int
    scene: Optional[str] = None


@app.post("/api/agent/undo-unity")
async def undo_unity_run(req: UndoRequest):
    """Revert everything a finished request changed in Unity (back to its undo point)."""
    if agent_planner.is_running:
        raise HTTPException(409, "Stop the agent before undoing.")
    try:
        return await unity_bridge.call("Unity_RevertToUndoPoint", req.model_dump())
    except Exception as e:
        raise HTTPException(400, str(e))


@app.post("/api/agent/stop")
def stop_agent():
    agent_planner.stop()
    return {"success": True}


@app.post("/api/agent/reset")
def reset_agent():
    if agent_planner.is_running:
        raise HTTPException(409, "Stop the agent first")
    agent_planner.reset_history()
    return {"success": True}


@app.get("/api/agent/status")
def get_agent_status():
    return {"is_running": agent_planner.is_running, "current_goal": agent_planner.current_goal,
            "steps": agent_planner.steps, "execution_log": agent_planner.execution_log, "history": agent_planner.history}


@app.get("/api/artifacts")
def list_artifacts():
    return artifact_generator.read_all()


# ------------------------------------------------------------------ websockets

@app.websocket("/ws/watcher")
async def websocket_watcher(websocket: WebSocket):
    await websocket.accept()
    watcher_clients.append(websocket)
    await websocket.send_json({"type": "STATUS", **_watcher_status(), "recent_events": event_detector.event_history[:20]})
    try:
        while True:
            data = await websocket.receive_json()
            if not isinstance(data, dict):
                continue
            try:
                if "target_hwnd" in data:
                    _select_window(data.get("target_hwnd"), data.get("target_title"))
                if "roi" in data:
                    _set_roi(data["roi"])
                if "fps" in data:
                    settings_manager.update_watcher_settings({"fps": min(10.0, max(0.5, float(data["fps"])))})
            except (ValueError, TypeError) as e:
                await websocket.send_json({"type": "ERROR", "message": str(e)})
            action = data.get("action")
            if action in ("start", "stop", "toggle"):
                await _set_watching(action == "start" or (action == "toggle" and not active_capture_state["is_running"]))
            elif any(k in data for k in ("target_hwnd", "roi")):
                await _broadcast_watcher({"type": "STATUS", **_watcher_status()})
    except (WebSocketDisconnect, RuntimeError, ValueError):
        pass
    finally:
        if websocket in watcher_clients:
            watcher_clients.remove(websocket)


@app.websocket("/ws/agent")
async def websocket_agent(websocket: WebSocket):
    await websocket.accept()
    queue: asyncio.Queue = asyncio.Queue()
    agent_queues[websocket] = queue
    await websocket.send_json({"event": "INIT", "is_running": agent_planner.is_running,
                               "current_goal": agent_planner.current_goal, "steps": agent_planner.steps,
                               "execution_log": agent_planner.execution_log})

    async def pump():
        while True:
            await websocket.send_json(await queue.get())

    sender = asyncio.create_task(pump())
    try:
        while True:
            await websocket.receive_text()  # keeps the socket open; the client doesn't send commands here
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        sender.cancel()
        agent_queues.pop(websocket, None)


FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
