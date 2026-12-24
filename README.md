<img src="frontend/public/logo.svg" width="96" alt="">

# Eye With AI Power

Tell it what you want in plain words ("a ground plane and a red ball that falls onto it") and an AI agent builds it in your open **Unity** project or **Blender** file. It checks its own work with screenshots and the Unity console, and then tells you what it did.

It runs on your PC. The app only accepts connections from this computer, and your keys stay in a local file.

## Download

1. Get `EyeWithAIPower-windows.zip` from the [latest release](https://github.com/jsrreddy-dev/Eye-With-AI-Power/releases/latest) and unzip it.
2. Run `EyeWithAIPower.exe` inside the folder. You don't need Python or Node.js.
3. Pick your AI and paste **your own API key**. No key is included; see [Bring your own key](#bring-your-own-key).

The app isn't code-signed, so Windows may show "Windows protected your PC" the first time: choose **More info**, then **Run anyway**. To update, replace the folder; your settings and keys are kept.

## What it does

- **Builds in Unity and Blender.** It can create and arrange objects, set up physics, lights, materials and UI, open and save scenes, and model, modify and export meshes in Blender. With your permission it can also write C# scripts and Blender Python.
- **Moves models from Blender to Unity in one step.** It exports with Unity's axes and scale, imports the file, and places it in the scene.
- **Checks its work.** It captures the Scene view or the Blender viewport, reads new Unity console errors, and reports anything it broke.
- **Live view of any window.** Watch Unity, Blender or any other app, and drag over an area to focus on it. Console errors, Play mode changes and large visual changes are logged as they happen. The agent can also look at any window on its own.
- **Reference images.** Paste, drop or attach up to 4 images (concept art, a screenshot) with your request.
- **Any AI, with your own key.** 48 cloud services, including Ollama Cloud, local models through Ollama or LM Studio, and any other OpenAI-compatible server. There is also an offline planner that needs no AI. Models that can't read images keep working: screenshots are dropped for them automatically. If Claude declines a request, it retries on a fallback Claude model.
- **Undo a whole request in Unity** with one button, and **Try again** on requests that failed. **Fix these errors** hands any Unity console errors back to the agent, which reads the script and changes only the lines that need it. Press Esc to stop a request.
- **A report for every run.** Each request produces a summary, a checklist, and a log of every action with its arguments and results.

## Supported versions

| App | Versions |
|---|---|
| Unity | 2019.4 and newer, including Unity 6 (tested on 6000.7 and 6000.3) |
| Blender | 2.80 and newer, including 4.x and 5.x and the Microsoft Store version (tested on 4.5 and 5.3) |
| Any other app | Watch only, through the live view |

Windows 10 or 11 is required: window capture uses Windows APIs.

## Run from source

You need Python 3.10+ and Node.js 18+ (Node.js is only used to build the UI on first run).

Double-click **`start.bat`**, or run:

```powershell
pip install -r requirements.txt
python run_desktop.py
```

The app opens in its own window. If WebView2 is unavailable, it opens in your browser instead; you can also force the browser with `python run_desktop.py --browser`. On first run the UI is built automatically. If port 8000 is busy, the app picks the next free port.

## Bring your own key

Everyone uses their own account with the AI service they choose, and that service bills them directly. Open **Settings**, pick the service, press **Get a key**, paste the key, and press **Save and test**. Then choose one of the models listed for your account.

| | Services |
|---|---|
| Cloud | Anthropic Claude, Google Gemini, OpenAI, xAI Grok, DeepSeek, Mistral, Cohere, Moonshot Kimi, Z.ai GLM, Alibaba Qwen, MiniMax, Meta, StepFun, Xiaomi MiMo, Inception Mercury, Upstage Solar, Arcee AI |
| Cloud, many models on one key | Ollama Cloud, OpenRouter, Vercel AI Gateway, OpenCode, Requesty, Poe, Kilo Gateway, Venice AI, Hugging Face, NVIDIA NIM, Groq, Cerebras, Together AI, Fireworks AI, SambaNova, DeepInfra, Nebius, Novita AI, SiliconFlow, BytePlus ModelArk, Baseten, CoreWeave, Crusoe, GMI Cloud, Friendli, io.net, Chutes, DigitalOcean, Vultr, Scaleway, OVHcloud |
| On your PC, no key | Ollama, LM Studio |
| Anything else | *Any other (OpenAI-compatible)*: enter its address, key and model. Works for vLLM, llama.cpp, LiteLLM, Azure OpenAI (`https://<resource>.openai.azure.com/openai/v1`) and similar |

The agent works by calling tools, so pick a model that supports tool calling.

Your key is stored unencrypted on your PC and is sent only to the service you picked. Don't share the settings file.

## Connect your apps

The setup screen opens the first time you start the app. You can reopen it later with the plug icon.

1. **Choose the AI.** Pick a provider, paste its key, choose a model, and press **Save and test**. For a free local option, install [Ollama](https://ollama.com), run `ollama pull qwen3:14b`, and pick *Ollama (local)*. Use a vision model such as `qwen3-vl` if you want it to see screenshots.
2. **Connect Unity.** Press **Install** next to your project. The app lists projects from Unity Hub, and you can also type a folder path. This adds one editor script, `Assets/Editor/EyeMCPBridge.cs`. Switch to Unity: it compiles for a few seconds and then connects by itself. Remove the file to uninstall.
3. **Connect Blender.** Press **Install the add-on**. It installs a startup script for every Blender version found, and your preferences are not changed. Restart Blender once if it was already open. The add-on also adds an *Eye AI* tab to the 3D view sidebar.

## Settings

- **Let the agent write code** is off by default. When on, the agent can create and edit C# scripts and run Python in Blender, with your user's permissions. Before it changes a script it saves a copy in `backups/` (for the downloaded app, `%LOCALAPPDATA%\EyeWithAIPower\backups`). Undo doesn't cover scripts.
- **Send screenshots to the AI** lets the agent check its work visually.
- **Most steps per request** limits how many actions one request can take (25 by default).
- **Live view settings:** frame rate, how much of the view must change to log a change, and which Unity events to show.

The downloaded app saves settings, keys, run reports and its log (`eye.log`) in `%LOCALAPPDATA%\EyeWithAIPower`. From source, settings and keys are in `config/providers.json`. Set `EYE_CONFIG_DIR` to keep them somewhere else. Keys can also come from environment variables such as `ANTHROPIC_API_KEY` or `GROQ_API_KEY`; `backend/config.py` has the name for each service.

## Development

```powershell
pip install -r requirements-dev.txt
python -m pytest                       # backend tests, no engines needed
cd frontend; npm install; npm run dev  # UI with hot reload on :5173 (run the backend too)
```

`backend/tests/blender_live_check.py` exercises every Blender tool inside a real Blender:

```powershell
blender -b --factory-startup --python backend/tests/blender_live_check.py
```

GitHub Actions runs the tests on every push and pull request.

To publish a release, set `APP_VERSION` in `backend/main.py`, commit, and push a matching tag (`v2.0.0`). GitHub Actions runs the tests, builds the app, checks that it starts, and publishes the zip. To build it yourself after `npm run build`:

```powershell
pip install pyinstaller
python -m PyInstaller --noconfirm EyeWithAIPower.spec   # writes dist/EyeWithAIPower
```

See [CLAUDE.md](CLAUDE.md) for the architecture.

## License

MIT
