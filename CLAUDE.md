# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A local desktop app: a FastAPI backend plus a React (Vite) UI. An AI agent uses it to build things in Unity and Blender through native tool calling, and it can watch any window. It is Windows-first: window enumeration and capture in `backend/watcher/capture.py` use `ctypes.windll`.

## Commands

```powershell
pip install -r requirements-dev.txt
python run_desktop.py            # backend + desktop window (pywebview); --browser, --port N. start.bat wraps it
python -m pytest                 # all backend tests; no engines or network needed
python -m pytest backend/tests/test_agent.py -k handoff   # a single test
```

Frontend (`frontend/`):

```powershell
npm install
npm run dev      # Vite on :5173, proxies /api and /ws to :8000 (run the backend too)
npm run build    # writes frontend/dist, which the backend serves at /
```

The backend mounts `frontend/dist` only if it exists when `backend/main.py` is imported. `run_desktop.py` builds it first if it is missing. For a quick backend alone, run `python -m uvicorn backend.main:app --port 8000`. Run backend code as the `backend` package from the repo root; it uses relative imports.

To test the Blender add-on inside a real Blender:

```powershell
blender -b --factory-startup --python backend/tests/blender_live_check.py
```

`.github/workflows/ci.yml` builds the frontend and runs the tests on every branch push and pull request.

Release: push a tag `vX.Y.Z` that matches `APP_VERSION` in `backend/main.py`. `.github/workflows/release.yml` tests, builds `EyeWithAIPower.spec` with PyInstaller, and publishes the zip. In the packaged app (`sys.frozen`) there is no console, and user data goes to `%LOCALAPPDATA%\EyeWithAIPower` (`DATA_DIR` in `backend/config.py`).

The tests' `conftest.py` points `EYE_CONFIG_DIR` at a temp directory and clears API-key environment variables, so the tests never touch real settings. pytest-asyncio is not installed: async code is tested with `asyncio.run`.

## Architecture

**Engines over JSON-RPC 2.0** (`backend/mcp_client/client.py`, `BridgeError`/`BridgeUnavailable`):
- Unity: HTTP `http://127.0.0.1:{port}/mcp`, with ports from `DEFAULT_UNITY_PORTS`. The server is `backend/engine_bridges/unity/EyeMCPBridge.cs`, one editor script that the setup copies into `Assets/Editor/`. It works on Unity 2019.4 through 6.x: it finds types by reflection, and main-thread work is marshalled through `EditorApplication.update`.
- Blender: newline-delimited JSON over TCP, ports 9876 to 9880. The server is `backend/engine_bridges/blender/eye_blender_addon.py`, installed as a *startup script* for every detected Blender version, including the Microsoft Store build's virtualized AppData. It runs `bpy` work on the main thread through a `bpy.app.timers` queue.
- Both servers write a discovery file (`%LOCALAPPDATA%\EyeWithAIPower\{unity,blender}\<pid>.json`). `connect()` tries the last port and then probes the others in parallel; a refused connect on Windows costs about 1 to 2 s, so `CONNECT_TIMEOUT` is short. `check_health()` skips probing when no editor process or discovery file exists.
- The files under `engine_bridges/` run *inside* the engines. The backend does not import them. When you add a tool, you need three entries: one in `backend/agent/tools.py`, one in the engine-side dispatch table, and (Unity) the tool description list in the `.cs`. When you change an engine-side file, bump `BridgeVersion` (C#) or `BRIDGE_VERSION` (add-on): the UI uses them to offer updates.

**Agent** (`backend/agent/planner.py`, `AgenticPlanner`):
- `run_loop(goal, images=None)` keeps a provider-neutral transcript made of three message kinds:
  - `user` with `text` and `images`
  - `assistant` with `text`, `tool_calls` and `raw`
  - `tool` with `results`
- `provider_manager.complete(system, messages, tools)` runs each turn, and `_run_tool` executes the tool calls.
- Tool results are real. A failed call comes back to the model as an error and is shown as FAILED; nothing is simulated.
- Events go to `subscribe()` listeners, which `main.py` fans out to `/ws/agent` (one queue per socket).
- `eye_*` tools are implemented in `_dispatch`: plan, list windows, look at a window, Blender→Unity handoff, and reading and editing scripts (`backend/agent/scripts.py`, directly on disk so it works while the project doesn't compile; edits are backed up to `DATA_DIR/backups`, and overwriting a script the model hasn't read is refused). A tool's `needs` field limits it to runs where those engines are connected.
- Code tools (`code: True`) are offered only when `agent.allow_code_execution` is on.
- Run reports are written to `artifacts/` (gitignored) and served by `GET /api/artifacts`.

**Providers** (`backend/providers/manager.py`):
- Each provider `type` has its own adapter: `anthropic` (SDK), `gemini` (REST), `openai_compatible` (OpenAI, OpenRouter, Groq, Ollama, custom and the rest; add one with a `_cloud(...)` line in `DEFAULT_PROVIDERS`) and `offline` (a keyword planner, used only when the user selects it).
- Local Ollama (not `ollama_cloud`) goes through its native `/api/chat` (`_ollama_complete`), because only that can set `num_ctx`; the default context is smaller than our tool list and silently drops the goal.
- A missing key raises `ProviderError`. It never falls back silently.
- Anthropic requests use streaming plus `get_final_message`, prompt caching, and, for current Opus/Sonnet/Fable models, the server-side refusal fallback beta (`CLAUDE_FALLBACK_MODELS`).
- Gemini replays its own raw parts to keep thought signatures.
- If a model rejects images, `complete` retries without them and remembers that model as text-only for the session.

**Settings** (`backend/config.py`):
- Stored in `config/providers.json` under `DATA_DIR` (the repo, or the user's profile when packaged), or under `EYE_CONFIG_DIR`, and merged over the defaults.
- Real keys are stored in plaintext. The file is gitignored; never commit it.
- `get_public_settings()` returns masked keys only, and `update_provider` ignores masked values.

**Security**: `backend/security.py` `LocalOnlyMiddleware` rejects any request whose Host or Origin isn't loopback (HTTP 403, or WebSocket close code 4403). This blocks DNS rebinding and cross-site requests from other web pages. There is no CORS.

**Watcher**: `watcher_stream_loop` in `main.py` captures only while it is running *and* a `/ws/watcher` client is connected.
- Pipeline: `capture_engine.capture_frame` (`PrintWindow` with a screen-grab fallback, cropped to the DWM frame, region in window pixels) → `event_detector.process_frame` → `FRAME`/`EVENT` messages.
- Unity console errors and Play mode changes come from polling the bridge (`_engine_events`), not from pixels.
- `CaptureError` is raised instead of returning fake frames.

**Frontend**: `App.jsx` holds health, settings and dialogs. `useAgent.js` owns the `/ws/agent` stream and run history (localStorage `eye.runs.v2`, with images stripped). `api.js` has `api()` (throws with the server's `detail`) and `useSocket()` (reconnects with backoff). Styling is plain CSS in `src/index.css` with the design tokens in `:root`; icons come from `lucide-react`.
