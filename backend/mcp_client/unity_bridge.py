import asyncio
import json
import time
import logging
import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

import psutil

from .client import BridgeUnavailable, JsonRpcClient

logger = logging.getLogger("unity_bridge")

DEFAULT_UNITY_PORTS = [8080, 8090, 7890, 8091, 8092, 8093, 8094, 8095]
BRIDGE_SOURCE = Path(__file__).resolve().parent.parent / "engine_bridges" / "unity" / "EyeMCPBridge.cs"
DISCOVERY_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "EyeWithAIPower" / "unity"
_HUB_DIR = Path(os.environ.get("APPDATA", Path.home())) / "UnityHub"
_VERSION_RE = re.compile(r"BridgeVersion\s*=\s*\"([^\"]+)\"")


def project_version(project: str) -> Optional[str]:
    """The Unity version a project was last opened with (ProjectSettings/ProjectVersion.txt)."""
    try:
        text = (Path(project) / "ProjectSettings" / "ProjectVersion.txt").read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    m = re.search(r"m_EditorVersion:\s*(\S+)", text)
    return m.group(1) if m else None


def bridge_version_of(path: Path) -> Optional[str]:
    try:
        m = _VERSION_RE.search(path.read_text(encoding="utf-8", errors="ignore"))
        return m.group(1) if m else "1.x"
    except OSError:
        return None


CURRENT_BRIDGE_VERSION = bridge_version_of(BRIDGE_SOURCE)


def _unity_version_key(v: str):
    nums = re.findall(r"\d+", v)
    return tuple(int(n) for n in nums[:4])


class UnityBridge:
    """Finds Unity editors running the Eye bridge and sends them JSON-RPC tool calls."""

    def __init__(self, port: int = 8080):
        self.port = port
        self.info: Optional[Dict[str, Any]] = None

    @property
    def client(self) -> JsonRpcClient:
        return JsonRpcClient(http_url=f"http://127.0.0.1:{self.port}/mcp")

    # ---------- discovery ----------

    @staticmethod
    def discover_editors() -> List[Dict[str, Any]]:
        """Editors that announced themselves through the bridge's discovery files."""
        editors = []
        if not DISCOVERY_DIR.is_dir():
            return editors
        for f in DISCOVERY_DIR.glob("*.json"):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                if not psutil.pid_exists(int(data.get("pid", -1))):
                    f.unlink(missing_ok=True)  # editor crashed without cleaning up
                    continue
                editors.append(data)
            except (OSError, ValueError):
                continue
        return editors

    @staticmethod
    def installed_editors() -> List[Dict[str, Any]]:
        roots = {Path(r"C:\Program Files\Unity\Hub\Editor"), Path(r"C:\Program Files (x86)\Unity\Hub\Editor")}
        try:  # custom install location chosen in Unity Hub
            custom = json.loads((_HUB_DIR / "secondaryInstallPath.json").read_text(encoding="utf-8"))
            if custom:
                roots.add(Path(custom))
        except (OSError, ValueError):
            pass
        found: Dict[str, Dict[str, Any]] = {}
        for root in roots:
            if not root.is_dir():
                continue
            for item in root.iterdir():
                exe = item / "Editor" / "Unity.exe"
                if exe.exists():
                    found[item.name] = {"version": item.name, "path": str(item), "executable": str(exe)}
        for proc in UnityBridge._editor_processes():  # editors installed outside the Hub
            exe = Path(proc["exe"] or "")
            version = exe.parent.parent.name if exe.name.lower() == "unity.exe" else None
            if version and version not in found:
                found[version] = {"version": version, "path": str(exe.parent.parent), "executable": str(exe)}
        return sorted(found.values(), key=lambda e: _unity_version_key(e["version"]), reverse=True)

    @staticmethod
    def _editor_processes() -> List[Dict[str, Any]]:
        procs = []
        for proc in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
            try:
                if (proc.info["name"] or "").lower() != "unity.exe":
                    continue
                cmd = proc.info["cmdline"] or []
                lowered = [c.lower() for c in cmd]
                if "-batchmode" in lowered or any("assetimportworker" in c for c in lowered):
                    continue  # background import workers, not editors
                project = None
                if "-projectpath" in lowered:
                    i = lowered.index("-projectpath")
                    project = cmd[i + 1] if i + 1 < len(cmd) else None
                procs.append({"pid": proc.info["pid"], "exe": proc.info["exe"], "project_path": project})
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return procs

    @staticmethod
    def hub_projects() -> List[Dict[str, Any]]:
        """Projects listed in Unity Hub, with whether our bridge is installed in each."""
        try:
            data = json.loads((_HUB_DIR / "projects-v1.json").read_text(encoding="utf-8")).get("data", {})
        except (OSError, ValueError):
            data = {}
        projects = []
        for entry in data.values():
            path = entry.get("path")
            if not path or not Path(path).is_dir():
                continue
            projects.append({
                "title": entry.get("title") or Path(path).name,
                "path": path,
                "version": entry.get("version") or project_version(path),
                "last_modified": entry.get("lastModified", 0),
                **UnityBridge.bridge_status(path),
            })
        projects.sort(key=lambda p: p["last_modified"], reverse=True)
        return projects

    @staticmethod
    def bridge_status(project_path: str) -> Dict[str, Any]:
        existing = UnityBridge._find_installed_bridge(Path(project_path))
        version = bridge_version_of(existing) if existing else None
        return {
            "bridge_installed": existing is not None,
            "bridge_version": version,
            "bridge_outdated": existing is not None and version != CURRENT_BRIDGE_VERSION,
        }

    @staticmethod
    def _find_installed_bridge(project: Path) -> Optional[Path]:
        assets = project / "Assets"
        default = assets / "Editor" / "EyeMCPBridge.cs"
        if default.exists():
            return default
        if assets.is_dir():
            for hit in assets.rglob("EyeMCPBridge.cs"):
                return hit
        return None

    def detect_unity_installation(self) -> Dict[str, Any]:
        editors = self.installed_editors()
        running = self._editor_processes()
        return {
            "installed_versions": editors,
            "has_unity_installed": bool(editors),
            "is_unity_editor_running": bool(running),
            "is_unity_hub_running": any("unity hub" in (p.name() or "").lower() for p in psutil.process_iter(["name"])),
            "running_editors": running,
            "open_project_has_bridge": any(e["project_path"] and self.bridge_status(e["project_path"])["bridge_installed"] for e in running),
        }

    # ---------- connection ----------

    async def connect(self) -> bool:
        """Probes known ports in parallel (a refused localhost connect takes ~2 s on Windows); the first in order that answers wins."""
        candidates = [e["port"] for e in self.discover_editors() if e.get("port")] + [self.port] + DEFAULT_UNITY_PORTS
        order = [p for p in dict.fromkeys(candidates) if p != self.port]

        async def probe(port):
            try:
                info = await JsonRpcClient(http_url=f"http://127.0.0.1:{port}/mcp").call_http("ping", timeout=3)
                return info if isinstance(info, dict) and info.get("status") == "connected" else None
            except Exception:
                return None

        info = await probe(self.port)  # fast path: the port that worked last time
        if info:
            self.info = info
            return True
        for port, info in zip(order, await asyncio.gather(*(probe(p) for p in order))):
            if info:
                self.port, self.info = port, info
                return True
        self.info = None
        return False

    async def call(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = 45.0) -> Any:
        try:
            return await self.client.call_http(method, params, timeout=timeout)
        except BridgeUnavailable:
            # The editor may have restarted on another port after a recompile.
            if await self.connect():
                return await self.client.call_http(method, params, timeout=timeout)
            raise BridgeUnavailable(
                "Unity is not connected. Open your project in Unity and add the bridge from the setup screen.")

    def _cached_detection(self) -> Dict[str, Any]:
        """Install scans touch the disk and every process; health is polled often, so reuse them briefly."""
        now = time.monotonic()
        if getattr(self, "_detect_cache", None) is None or now - self._detect_cache[0] > 20:
            self._detect_cache = (now, self.detect_unity_installation())
        return self._detect_cache[1]

    async def check_health(self) -> Dict[str, Any]:
        # Nothing to probe if the app isn't running and nothing announced itself (saves a slow refused connect).
        connected = await self.connect() if (self._editor_processes() or self.discover_editors()) else False
        if not connected:
            self.info = None
        info = self.info or {}
        return {
            "connected": connected,
            "active_port": self.port,
            "project_info": info,
            "editors": self.discover_editors(),
            "detection": self._cached_detection(),
            "bridge_outdated": connected and info.get("bridgeVersion") != CURRENT_BRIDGE_VERSION,
            "status_message": (
                f"Connected to {info.get('projectName', 'Unity')} (Unity {info.get('unityVersion', '?')}) on port {self.port}"
                if connected else "Unity bridge not connected"
            ),
        }

    async def test_bridge(self) -> Dict[str, Any]:
        health = await self.check_health()
        if not health["connected"]:
            return {
                "success": False,
                "message": "Unity bridge not reachable. Open the project in Unity, install the bridge, and wait for Unity to finish compiling.",
                "details": health,
            }
        try:
            hierarchy = await self.call("Unity_GetHierarchy", {"maxDepth": 1, "includeComponents": False})
            info = health["project_info"]
            return {
                "success": True,
                "message": f"Talking to '{info.get('projectName')}' in Unity {info.get('unityVersion')} on port {self.port}.",
                "scene": hierarchy.get("sceneName") or "Untitled",
                "root_objects": len(hierarchy.get("rootObjects", [])),
                "port": self.port,
                "project_info": info,
            }
        except Exception as e:
            return {"success": False, "message": f"Bridge answered but a scene query failed: {e}", "details": health}

    # ---------- install ----------

    def install_bridge(self, project_path: str) -> Dict[str, Any]:
        """Copies (or updates) EyeMCPBridge.cs into a Unity project. Unity compiles it on next focus."""
        project = Path(project_path.strip().strip('"')).expanduser()
        if project.name.lower() == "assets":
            project = project.parent
        if not (project / "Assets").is_dir() or not (project / "ProjectSettings").is_dir():
            raise ValueError(f"'{project}' is not a Unity project (it needs Assets and ProjectSettings folders)")
        if not BRIDGE_SOURCE.exists():
            raise FileNotFoundError(f"Bridge source missing: {BRIDGE_SOURCE}")

        existing = self._find_installed_bridge(project)
        target = existing or project / "Assets" / "Editor" / "EyeMCPBridge.cs"
        target.parent.mkdir(parents=True, exist_ok=True)
        previous = bridge_version_of(target) if existing else None
        shutil.copyfile(BRIDGE_SOURCE, target)
        action = "Updated" if existing else "Installed"
        return {
            "success": True,
            "exported_to": str(target),
            "previous_version": previous,
            "version": CURRENT_BRIDGE_VERSION,
            "message": f"{action} the bridge in {project.name}. Switch to Unity; it compiles and connects automatically.",
        }

    export_bridge_script = install_bridge  # name used by older UI code
