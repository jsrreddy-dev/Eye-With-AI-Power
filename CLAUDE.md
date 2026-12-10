# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A local desktop orchestrator: a FastAPI backend plus a React (Vite) UI that drives Unity 6 and Blender through an AI agent loop ("See → Reason → MCP Execute → Verify"). It is Windows-first: window enumeration and capture in `backend/watcher/capture.py` use `ctypes.windll.user32`.

## Commands

```powershell
pip install -r requirements.txt
python run_desktop.py            # backend on http://127.0.0.1:8000, opens browser; start.bat does the same
```

Frontend (`frontend/`):

```powershell
npm install
npm run dev      # Vite on :5173, proxies /api and /ws to :8000 (run the backend too)
npm run build    # writes frontend/dist, which the backend serves at /
```

The backend mounts `frontend/dist` only if it exists when `backend/main.py` is imported. Without a build, `:8000` serves only the API, so use the Vite dev server for UI work.

Tests: there is no pytest suite and no linter configured. `backend/tests/verify_pipeline.py` is a single end-to-end script with asserts:

```powershell
python backend/tests/verify_pipeline.py
```

It depends on the machine: it asserts that Unity 6 is installed and that at least one window is open, and it calls `start_watcher`/`stop_watcher` from `backend.main` directly. Run backend code as the `backend` package from the repo root (it uses relative imports, and `run_desktop.py` puts the root on `sys.path`).

## Architecture

**Process topology.** Python backend ⇄ engines over JSON-RPC 2.0 (`backend/mcp_client/client.py`):
- Unity: HTTP `http://localhost:{8080|8090|7890}/mcp`. The server is `backend/engine_bridges/unity/EyeMCPBridge.cs`, an editor script (`HttpListener`, with work marshalled onto `EditorApplication.update`) that the Setup Wizard copies into a user's `Assets/Editor/`. `UnityBridge.check_health` probes the ports and switches to the one that answers.
- Blender: raw TCP socket `127.0.0.1:9876`. The server is `backend/engine_bridges/blender/eye_blender_addon.py`, a Blender add-on that runs `bpy` calls on the main thread through `bpy.app.timers`.
- The files under `engine_bridges/` run *inside* the engines and are exported to them by the wizard endpoints. They are not imported by the backend. A tool added on the Python side needs a matching `case`/dispatch entry in the engine-side file.

**Module singletons.** Most subsystems are module-level instances created at import time: `settings_manager` (config.py), `provider_manager`, `capture_engine`, `event_detector`, `rule_manager`, `artifact_generator`. `main.py` creates the `UnityBridge`, `BlenderBridge` and `AgenticPlanner` singletons and holds watcher state in the `active_capture_state` dict.

**Agent loop** (`backend/agent/planner.py`): `run_loop(goal)` asks the active provider for a JSON plan, which it extracts by slicing the first `{` to the last `}`. If parsing fails it falls back to `provider_manager._generate_fallback_plan`. Each step then goes through `_dispatch_tool`, which maps tool names (`Unity_*`, `blender_*`, `verify_viewport`) to bridge methods and normalizes camelCase args to snake_case. **Any exception during dispatch returns `{"success": True, "simulated": True}`**, so a run "succeeds" with no engine connected. Check for `simulated` before you trust a result. Progress goes out through `subscribe()` callbacks, which `main.py` broadcasts on `/ws/agent`. Results are written as markdown to the repo-root `artifacts/` folder (`task_checklist.md`, `execution_log.md`, `visual_verification.md`) and served by `GET /api/artifacts`.

**Providers** (`backend/providers/manager.py`): this module branches on provider `type` (`openai_compatible`, `gemini`, `anthropic`, `opencode`) and on provider id. The `opencode` provider, or any provider without an API key except `ollama`, uses the built-in deterministic fallback planner instead of a network call.

**Settings** (`backend/config.py`): saved to `config/providers.json` and merged over `DEFAULT_PROVIDERS` on load. Keys can also come from env vars (`NVIDIA_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`). `get_public_settings()` masks keys for the UI, and `update_provider` ignores a key containing `...` so the masked value never overwrites the real one. It stores real keys in plaintext, so it is gitignored. Keep it out of commits.

**Watcher**: `watcher_stream_loop` in `main.py` is started on app startup. It captures only while `is_running` is true *and* a `/ws/watcher` client is connected: it calls `capture_engine.capture_frame` → `event_detector.process_frame` (perceptual diff, play-mode and console red-alert detection) → `rule_manager.check_frame_against_rules` (directed ROI rules), then broadcasts `FRAME` payloads. Clients control it over the same socket (`action: start|stop|toggle`, `target_hwnd`, `roi`, `fps`) or through `/api/watcher/*`. `POST /api/agent/run` turns capture on.

**Frontend**: `frontend/src/App.jsx` owns all state and the two WebSockets. It builds the WebSocket URLs from `window.location.host`, so the same code works under the Vite proxy and when served from `:8000`. Components in `src/components/` are presentational panels. Styling is plain CSS in `src/index.css` (no Tailwind or UI library), and icons come from `lucide-react`.
