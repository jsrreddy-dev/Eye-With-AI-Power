import os
import asyncio
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import settings_manager
from .mcp_client.unity_bridge import UnityBridge
from .mcp_client.blender_bridge import BlenderBridge
from .providers.manager import provider_manager
from .watcher.capture import capture_engine
from .watcher.detector import event_detector
from .watcher.rules import rule_manager
from .agent.planner import AgenticPlanner
from .agent.artifacts import artifact_generator, WORKSPACE_ARTIFACTS_DIR

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("eye_main")

app = FastAPI(title="Eye With AI Power - Desktop Orchestrator", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Core singletons
unity_bridge = UnityBridge()
blender_bridge = BlenderBridge()
agent_planner = AgenticPlanner(unity_bridge, blender_bridge)

# Active connected WebSocket clients
watcher_clients: List[WebSocket] = []
agent_clients: List[WebSocket] = []

# Watcher state: start/stop control & application window capture
active_capture_state = {
    "is_running": False,          # User controlled Start/Stop toggle
    "target_hwnd": None,          # HWND of targeted application window
    "target_title": "All Desktop Displays",
    "roi": None,
    "fps": 2.0
}

# --- Background Watcher Streaming Task ---
watcher_task: Optional[asyncio.Task] = None

async def watcher_stream_loop():
    logger.info("Watcher background loop initialized")
    while True:
        try:
            # Only capture if explicitly started by user
            if not active_capture_state["is_running"]:
                await asyncio.sleep(0.3)
                continue

            fps = float(settings_manager.settings.get("watcher", {}).get("fps", active_capture_state["fps"]))
            sleep_duration = max(0.1, 1.0 / max(0.5, fps))

            if watcher_clients:
                # Capture targeted application window
                roi = active_capture_state.get("roi")
                target_hwnd = active_capture_state.get("target_hwnd")
                
                frame = capture_engine.capture_frame(target_hwnd=target_hwnd, roi=roi, max_dimension=1024, quality=70)
                
                # Detect visual shifts, play mode, and console red alerts
                event = event_detector.process_frame(frame, roi=roi)
                rule_manager.check_frame_against_rules(frame.get("raw_image"))

                # Package payload
                payload = {
                    "type": "FRAME",
                    "is_running": True,
                    "target_hwnd": target_hwnd,
                    "target_title": active_capture_state.get("target_title"),
                    "width": frame["width"],
                    "height": frame["height"],
                    "image": frame["base64"],
                    "diff_pct": event.get("diff_pct", 0.0) if event else 0.0,
                    "event": event,
                    "recent_events": event_detector.event_history[:10]
                }

                # Broadcast to connected clients
                disconnected = []
                for ws in watcher_clients:
                    try:
                        await ws.send_json(payload)
                    except Exception:
                        disconnected.append(ws)

                for ws in disconnected:
                    if ws in watcher_clients:
                        watcher_clients.remove(ws)

            await asyncio.sleep(sleep_duration)
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.warning(f"Watcher loop error: {e}")
            await asyncio.sleep(1.0)

# Wire agent planner events to agent WebSockets
def on_agent_event(event_data: Dict[str, Any]):
    async def broadcast():
        disconnected = []
        for ws in agent_clients:
            try:
                await ws.send_json(event_data)
            except Exception:
                disconnected.append(ws)
        for ws in disconnected:
            if ws in agent_clients:
                agent_clients.remove(ws)

    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            asyncio.create_task(broadcast())
    except Exception:
        pass

agent_planner.subscribe(on_agent_event)

@app.on_event("startup")
async def startup_event():
    global watcher_task
    watcher_task = asyncio.create_task(watcher_stream_loop())

@app.on_event("shutdown")
async def shutdown_event():
    global watcher_task
    if watcher_task:
        watcher_task.cancel()

# --- REST Endpoints ---

@app.get("/api/health")
async def get_health():
    """In-Engine Health Diagnostics for Unity 6 & Blender."""
    unity_status = await unity_bridge.check_health()
    blender_status = await blender_bridge.check_health()
    active_prov = settings_manager.settings.get("active_provider", "gemini")
    open_windows = capture_engine.get_open_windows()
    
    return {
        "status": "online",
        "unity": unity_status,
        "blender": blender_status,
        "active_provider": active_prov,
        "watcher_running": active_capture_state["is_running"],
        "target_window": {
            "hwnd": active_capture_state["target_hwnd"],
            "title": active_capture_state["target_title"]
        },
        "open_windows": open_windows[:15]
    }

# --- Watcher Control Endpoints ---

@app.get("/api/watcher/windows")
def list_open_windows():
    """Returns list of open application windows for window capture."""
    return capture_engine.get_open_windows()

@app.post("/api/watcher/start")
async def start_watcher():
    """Starts the watcher capture stream."""
    active_capture_state["is_running"] = True
    # Broadcast status to all connected watcher clients
    for ws in watcher_clients:
        try:
            await ws.send_json({"type": "STATUS", "is_running": True, "target_title": active_capture_state["target_title"]})
        except Exception:
            pass
    return {"success": True, "is_running": True}

@app.post("/api/watcher/stop")
async def stop_watcher():
    """Stops/pauses the watcher capture stream to conserve resources."""
    active_capture_state["is_running"] = False
    for ws in watcher_clients:
        try:
            await ws.send_json({"type": "STATUS", "is_running": False})
        except Exception:
            pass
    return {"success": True, "is_running": False}

class SelectWindowRequest(BaseModel):
    hwnd: Optional[int] = None
    title: Optional[str] = None

@app.post("/api/watcher/select-window")
async def select_target_window(req: SelectWindowRequest):
    """Sets the specific application window to capture."""
    active_capture_state["target_hwnd"] = req.hwnd
    active_capture_state["target_title"] = req.title or "Selected Window"
    # Auto-start capture when a window is selected if stopped
    active_capture_state["is_running"] = True
    return {
        "success": True,
        "target_hwnd": req.hwnd,
        "target_title": active_capture_state["target_title"],
        "is_running": True
    }

@app.get("/api/watcher/status")
def get_watcher_status():
    return {
        "is_running": active_capture_state["is_running"],
        "target_hwnd": active_capture_state["target_hwnd"],
        "target_title": active_capture_state["target_title"],
        "roi": active_capture_state["roi"],
        "fps": active_capture_state["fps"]
    }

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
    updates = {}
    if req.api_key is not None:
        updates["api_key"] = req.api_key
    if req.base_url is not None:
        updates["base_url"] = req.base_url
    if req.model is not None:
        updates["model"] = req.model
    settings_manager.update_provider(req.provider_id, updates)
    return {"success": True, "settings": settings_manager.get_public_settings()}

class SetActiveProviderRequest(BaseModel):
    provider_id: str

@app.post("/api/providers/active")
def set_active_provider(req: SetActiveProviderRequest):
    settings_manager.set_active_provider(req.provider_id)
    return {"success": True, "active_provider": req.provider_id}

@app.get("/api/providers/{provider_id}/models")
async def get_provider_models(provider_id: str):
    models = await provider_manager.list_models(provider_id)
    return {"provider_id": provider_id, "models": models}

class QueryModelsRequest(BaseModel):
    api_key: Optional[str] = None

@app.post("/api/providers/{provider_id}/models")
async def query_provider_models(provider_id: str, req: QueryModelsRequest):
    if req.api_key:
        settings_manager.update_provider(provider_id, {"api_key": req.api_key})
    models = await provider_manager.list_models(provider_id, api_key=req.api_key)
    return {"provider_id": provider_id, "models": models}

class SetModelRequest(BaseModel):
    provider_id: str
    model: str

@app.post("/api/providers/set-model")
def set_provider_model_endpoint(req: SetModelRequest):
    settings_manager.set_provider_model(req.provider_id, req.model)
    return {"success": True, "provider_id": req.provider_id, "model": req.model}

@app.post("/api/providers/test/{provider_id}")
async def test_provider(provider_id: str):
    return await provider_manager.test_connection(provider_id)

class ExportUnityRequest(BaseModel):
    target_project_path: str

@app.post("/api/wizard/export-unity-bridge")
def export_unity_bridge(req: ExportUnityRequest):
    try:
        res = unity_bridge.export_bridge_script(req.target_project_path)
        return res
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

class ExportBlenderRequest(BaseModel):
    target_folder: str

@app.post("/api/wizard/export-blender-addon")
def export_blender_addon(req: ExportBlenderRequest):
    try:
        res = blender_bridge.export_addon_script(req.target_folder)
        return res
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/api/wizard/ping-unity")
async def ping_unity():
    return await unity_bridge.check_health()

@app.post("/api/wizard/test-unity")
async def test_unity():
    """Explicitly tests the Unity MCP Bridge when clicked by the user without creating persistent scene objects."""
    return await unity_bridge.test_bridge()

@app.post("/api/wizard/ping-blender")
async def ping_blender():
    return await blender_bridge.check_health()

@app.post("/api/wizard/test-blender")
async def test_blender():
    """Explicitly tests the Blender MCP Bridge when clicked by the user."""
    return await blender_bridge.test_bridge()

# --- Agentic Execution API ---

class AgentGoalRequest(BaseModel):
    goal: str
    roi: Optional[Dict[str, int]] = None

@app.post("/api/agent/run")
async def run_agent(req: AgentGoalRequest):
    if agent_planner.is_running:
        raise HTTPException(status_code=400, detail="Agent loop is already running")
    # Temporarily activate watcher for visual verification during agent execution
    active_capture_state["is_running"] = True
    asyncio.create_task(agent_planner.run_loop(req.goal, req.roi))
    return {"success": True, "message": "Agent loop initiated", "goal": req.goal}

@app.post("/api/agent/stop")
def stop_agent():
    agent_planner.stop()
    return {"success": True, "message": "Agent loop cancelled"}

@app.get("/api/agent/status")
def get_agent_status():
    return {
        "is_running": agent_planner.is_running,
        "current_goal": agent_planner.current_goal,
        "steps": agent_planner.steps,
        "execution_count": len(agent_planner.execution_log)
    }

# --- Artifacts API ---

@app.get("/api/artifacts")
def list_artifacts():
    artifacts = {}
    for item in ["task_checklist.md", "execution_log.md", "visual_verification.md"]:
        p = WORKSPACE_ARTIFACTS_DIR / item
        if p.exists():
            try:
                with open(p, "r", encoding="utf-8") as f:
                    artifacts[item] = f.read()
            except Exception:
                artifacts[item] = ""
    return artifacts

# --- WebSockets ---

@app.websocket("/ws/watcher")
async def websocket_watcher(websocket: WebSocket):
    await websocket.accept()
    watcher_clients.append(websocket)
    # Send initial state
    await websocket.send_json({
        "type": "STATUS",
        "is_running": active_capture_state["is_running"],
        "target_hwnd": active_capture_state["target_hwnd"],
        "target_title": active_capture_state["target_title"]
    })
    try:
        while True:
            data = await websocket.receive_json()
            if "action" in data:
                action = data["action"]
                if action == "start":
                    active_capture_state["is_running"] = True
                elif action == "stop":
                    active_capture_state["is_running"] = False
                elif action == "toggle":
                    active_capture_state["is_running"] = not active_capture_state["is_running"]

            if "target_hwnd" in data:
                active_capture_state["target_hwnd"] = data["target_hwnd"]
                active_capture_state["target_title"] = data.get("target_title", "Selected Window")

            if "roi" in data:
                active_capture_state["roi"] = data["roi"]

            if "fps" in data:
                active_capture_state["fps"] = float(data["fps"])
                settings_manager.update_watcher_settings({"fps": float(data["fps"])})
    except (WebSocketDisconnect, Exception):
        if websocket in watcher_clients:
            watcher_clients.remove(websocket)

@app.websocket("/ws/agent")
async def websocket_agent(websocket: WebSocket):
    await websocket.accept()
    agent_clients.append(websocket)
    await websocket.send_json({
        "event": "INIT",
        "is_running": agent_planner.is_running,
        "current_goal": agent_planner.current_goal,
        "steps": agent_planner.steps
    })
    try:
        while True:
            msg = await websocket.receive_text()
    except (WebSocketDisconnect, Exception):
        if websocket in agent_clients:
            agent_clients.remove(websocket)

# Serve frontend build if dist folder exists
FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
