# 👁️ Eye With AI Power
### Desktop Orchestrator for Unity 6 & Blender

**Eye With AI Power** is a next-generation desktop orchestrator that connects Unity 6 and Blender to multi-provider AI agents through an autonomous **"See -> Reason -> MCP Execute -> Verify"** real-time feedback loop.

---

## 🌟 Key Features

1. **In-Engine Health Check & Setup Wizard (First-Run Experience)**:
   - Auto-detects installed Unity 6000.3+ editors and running processes.
   - Pings Unity MCP Bridge ports (8080, 8090, 7890).
   - **1-Click Auto-Installer**: Exports `EyeMCPBridge.cs` directly into any Unity project's `Assets/Editor/` folder with zero external dependencies.
   - Native Unity 6 MCP relay guidance and UPM Git package alternatives.
   - Live handshake verification ping with latency metrics.

2. **Multi-Model API & Key Manager**:
   - Secure local storage for 6 top AI providers:
     - **OpenCode Zen / Free Tiers** (Built-in deterministic orchestrator)
     - **NVIDIA NIM** (Nemotron 340B & Llama 3.1 via `https://integrate.api.nvidia.com/v1`)
     - **Google Gemini** (Gemini 2.5/3 Pro & Flash via Google AI Studio API)
     - **Meta Llama / Local Endpoints** (Ollama at `http://localhost:11434/v1` or vLLM)
     - **OpenAI** (GPT-4o, GPT-4o-mini, o3-mini)
     - **Anthropic** (Claude 3.7 Sonnet, Claude 3.5 Haiku)
   - Real-time "Test Connection" button for each provider measuring live round-trip latency.

3. **The Local Watcher ("The Eye")**:
   - **Start / Stop Capture Control (Zero CPU Mode)**: Capture does not run continuously in the background. Users can toggle capture on/off with a single click in the UI or Header badge (`▶ Start Capture` / `⏸ Stop Capture`). When paused, CPU usage is 0%.
   - **Application & Window Capture**:
     - Automatically scans and lists open application windows (Unity Editor, Blender, etc.).
     - Captures only the target window area, dynamically tracking window movement or resizing.
     - Optional fallback to full desktop displays.
   - **Passive Event Detection**:
     - 1-2 FPS downscaled perceptual diff tracking when active.
     - Unity Play Mode state detection.
     - Console Red-Alert error detection (detects status bar / console error bursts).
     - Auto-generates cropped visual event cards on the live timeline.
   - **Directed Query Mode**:
     - Agent commands custom watch rules on coordinate bounding boxes `[x, y, w, h]`.
     - Interactive drag-to-select ROI bounding box tool on live stream.

4. **Agentic Planner & Executor ("The Brain & Hands")**:
   - Breaks high-level user requests into atomic MCP tool calls.
   - Dispatches in-engine Unity tools:
     - `Unity_GetHierarchy`: Inspects full active scene tree.
     - `Unity_CreateGameObject`: Spawns geometry with transform coordinates.
     - `Unity_ModifyComponent`: Configures Rigidbody, BoxCollider, Light, etc.
     - `Unity_AddUIElement`: Adds Canvas, Text, Button, Image, Slider.
     - `Unity_ReadConsoleLogs`: Fetches real-time Unity editor console logs.
     - `Unity_CaptureActiveView`: Captures active Scene View to PNG.
   - Dispatches Blender tools:
     - `blender_create_primitive`, `blender_modify_mesh`, `blender_center_pivot`, `blender_set_material`, `blender_export_asset` (FBX/glTF to Unity).
   - **Visual Verification & Self-Correction**: Checks resulting viewport and console logs; if errors or mismatches occur, applies self-correcting actions automatically.

5. **Verifiable Antigravity Artifacts**:
   - Generates and persists:
     - `task_checklist.md`: Action breakdown with status pills.
     - `execution_log.md`: Detailed tool execution traces with arguments and JSON results.
     - `visual_verification.md`: Perceptual visual diff and console health report.

---

## 🚀 Quick Start

### 1. Requirements
- Python 3.10+
- Node.js 18+ (for frontend development)
- Unity 6 (6000.3+) or Blender (3.0+)

### 2. Launching the Application
On Windows, simply double-click:
```cmd
start.bat
```

Or via terminal:
```bash
# 1. Install backend requirements
pip install -r requirements.txt

# 2. Start the Desktop Orchestrator
python run_desktop.py
```
This starts the backend on `http://127.0.0.1:8000` and automatically opens the Cyberpunk Studio interface in your browser.

---

## 🛠️ In-Engine Setup

### Unity 6 Bridge Setup
1. In the Eye With AI Power interface, click **Setup Wizard** in the top header.
2. Under **1-Click Auto-Installer**, enter your Unity project path and click **Install Bridge**.
3. Unity will compile `EyeMCPBridge.cs` in `Assets/Editor/` and open an in-engine server on `http://localhost:8080/mcp`.
4. Click **Verify Connection** to confirm a green handshake!

### Blender Addon Setup
1. In the Setup Wizard, switch to the **Blender MCP Addon** tab.
2. Click **Export Addon** to save `eye_blender_addon.py`.
3. In Blender, go to *Edit > Preferences > Add-ons > Install*, select `eye_blender_addon.py`, and enable it.
4. The bridge automatically listens on socket `127.0.0.1:9876`.

---

## 📁 Repository Structure

```
Eye-With-AI-Power/
├── backend/
│   ├── main.py                  # FastAPI server & WebSocket dispatchers
│   ├── config.py                # Provider & Watcher settings manager
│   ├── watcher/
│   │   ├── capture.py           # mss screen capture engine
│   │   ├── detector.py          # Perceptual diffing & red-alert console detector
│   │   └── rules.py             # Directed ROI watch rule manager
│   ├── mcp_client/
│   │   ├── client.py            # Universal JSON-RPC 2.0 client
│   │   ├── unity_bridge.py      # Unity 6 bridge connector & 1-click installer
│   │   └── blender_bridge.py    # Blender socket bridge connector
│   ├── providers/
│   │   └── manager.py           # Multi-provider client (Gemini, NIM, Ollama, etc.)
│   ├── agent/
│   │   ├── planner.py           # Autonomous See-Reason-Execute-Verify loop
│   │   └── artifacts.py         # Antigravity markdown artifact generator
│   └── engine_bridges/
│       ├── unity/EyeMCPBridge.cs
│       └── blender/eye_blender_addon.py
├── frontend/
│   ├── src/                     # React + Vanilla CSS glassmorphic studio UI
│   ├── dist/                    # Compiled production assets
│   └── vite.config.js
├── run_desktop.py               # Application launcher
├── start.bat                    # Windows 1-click starter
└── requirements.txt
```
