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

logger = logging.getLogger("blender_bridge")

DEFAULT_BLENDER_PORT = 9876
BLENDER_PORTS = [9876, 9877, 9878, 9879, 9880]
ADDON_SOURCE = Path(__file__).resolve().parent.parent / "engine_bridges" / "blender" / "eye_blender_addon.py"
ADDON_FILE = "eye_blender_addon.py"
_APPDATA = Path(os.environ.get("APPDATA", Path.home()))
_LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA", Path.home()))
_VERSION_RE = re.compile(r"(\d+)\.(\d+)")
_ADDON_VERSION_RE = re.compile(r'BRIDGE_VERSION\s*=\s*"([^"]+)"')


def _addon_version(path: Path) -> Optional[str]:
    try:
        m = _ADDON_VERSION_RE.search(path.read_text(encoding="utf-8", errors="ignore"))
        return m.group(1) if m else "1.x"
    except OSError:
        return None


CURRENT_ADDON_VERSION = _addon_version(ADDON_SOURCE)


def _store_versions(package_name: str) -> List[str]:
    """Installed Store package versions, from the registry (the WindowsApps folder itself is unreadable)."""
    try:
        import winreg
        key_path = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            names = [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
    except OSError:
        return []
    return [_major_minor(n.split("_")[1]) for n in names if n.startswith(package_name + "_") and _major_minor(n.split("_")[1])]


def _store_packages() -> List[Path]:
    """Microsoft Store builds keep their AppData in a private per-package folder."""
    root = _LOCALAPPDATA / "Packages"
    return sorted(root.glob("BlenderFoundation.Blender*")) if root.is_dir() else []


def _version_key(v: str):
    m = _VERSION_RE.search(v)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def _major_minor(text: str) -> Optional[str]:
    m = _VERSION_RE.search(text or "")
    return f"{m.group(1)}.{m.group(2)}" if m else None


class BlenderBridge:
    """Finds Blender installs, installs the add-on, and sends JSON-RPC tool calls over TCP."""

    def __init__(self, host: str = "127.0.0.1", port: int = DEFAULT_BLENDER_PORT):
        self.host = host
        self.port = port
        self.info: Optional[Dict[str, Any]] = None

    @property
    def client(self) -> JsonRpcClient:
        return JsonRpcClient(socket_host=self.host, socket_port=self.port)

    # ---------- detection ----------

    @staticmethod
    def installed_versions() -> List[Dict[str, Any]]:
        found: Dict[str, Dict[str, Any]] = {}
        roots = [Path(r"C:\Program Files\Blender Foundation"), Path(r"C:\Program Files (x86)\Blender Foundation"),
                 _LOCALAPPDATA / "Programs" / "Blender Foundation"]
        for root in roots:
            if not root.is_dir():
                continue
            for item in root.iterdir():
                exe = item / "blender.exe"
                version = _major_minor(item.name)
                if exe.exists() and version:
                    found[version] = {"version": version, "executable": str(exe), "store": False}
        # Store build: launched through its app alias; version comes from the package folder name.
        alias_dir = _LOCALAPPDATA / "Microsoft" / "WindowsApps"
        for alias in alias_dir.glob("BlenderFoundation.Blender_*") if alias_dir.is_dir() else []:
            launcher = alias / "blender-launcher.exe"
            versions = _store_versions(alias.name.split("_")[0])
            versions = sorted({v for v in versions if v}, key=_version_key)
            if launcher.exists():
                version = versions[-1] if versions else "store"
                found.setdefault(version, {"version": version, "executable": str(launcher), "store": True})
        for proc in BlenderBridge._processes():  # portable builds
            exe = proc.get("exe") or ""
            version = _major_minor(Path(exe).parent.name)
            if version and version not in found:
                found[version] = {"version": version, "executable": exe, "store": "WindowsApps" in exe}
        return sorted(found.values(), key=lambda v: _version_key(v["version"]), reverse=True)

    @staticmethod
    def _processes() -> List[Dict[str, Any]]:
        procs = []
        for proc in psutil.process_iter(["pid", "name", "exe"]):
            try:
                if (proc.info["name"] or "").lower() == "blender.exe":
                    procs.append({"pid": proc.info["pid"], "exe": proc.info["exe"]})
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return procs

    @staticmethod
    def _startup_targets(installs: List[Dict[str, Any]]) -> List[Path]:
        """The scripts/startup folders Blender reads at launch, per installed version."""
        normal_root = _APPDATA / "Blender Foundation" / "Blender"
        targets = []
        for inst in installs:
            v = inst["version"]
            if not _VERSION_RE.fullmatch(v):
                continue
            targets.append(normal_root / v / "scripts" / "startup")
            if inst.get("store"):  # Store builds read their private AppData copy first
                targets += [pkg / "LocalCache" / "Roaming" / "Blender Foundation" / "Blender" / v / "scripts" / "startup"
                            for pkg in _store_packages()]
        return list(dict.fromkeys(targets))

    def addon_status(self) -> List[Dict[str, Any]]:
        status = []
        for target in self._startup_targets(self.installed_versions()):
            f = target / ADDON_FILE
            if f.exists():
                version = _addon_version(f)
                status.append({"path": str(f), "version": version, "outdated": version != CURRENT_ADDON_VERSION})
        return status

    def detect_blender_installation(self) -> Dict[str, Any]:
        procs = self._processes()
        return {
            "installed_versions": self.installed_versions(),
            "is_blender_running": bool(procs),
            "running_processes": procs,
            "addon_installs": self.addon_status(),
        }

    # ---------- install ----------

    def install_addon(self) -> Dict[str, Any]:
        """Puts the add-on in Blender's startup scripts for every installed version, so it starts with Blender.
        No preference changes are needed, which also works while Blender is open (takes effect on restart)."""
        installs = self.installed_versions()
        versions = [v["version"] for v in installs]
        targets = self._startup_targets(installs)
        if not targets:
            raise FileNotFoundError("No Blender installation found. Install Blender from blender.org or the Microsoft Store first.")
        written = []
        for target in targets:
            target.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ADDON_SOURCE, target / ADDON_FILE)
            written.append(str(target / ADDON_FILE))
        running = bool(self._processes())
        return {
            "success": True,
            "installed_to": written,
            "version": CURRENT_ADDON_VERSION,
            "message": (f"Installed the Blender bridge for Blender {', '.join(versions) or '(all versions)'}. "
                        + ("Restart Blender to load it." if running else "It starts automatically when you open Blender.")),
        }

    def export_addon_script(self, target_folder: str) -> Dict[str, Any]:
        """Manual option: copy the add-on somewhere so it can be installed through Preferences > Add-ons."""
        folder = Path(target_folder).expanduser()
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ADDON_SOURCE, folder / ADDON_FILE)
        return {"success": True, "exported_to": str(folder / ADDON_FILE),
                "message": "Saved. In Blender: Edit > Preferences > Add-ons > Install from Disk, then enable 'Eye With AI Power Bridge'."}

    # ---------- connection ----------

    @staticmethod
    def discover_instances() -> List[Dict[str, Any]]:
        dirs = [_LOCALAPPDATA / "EyeWithAIPower" / "blender"]
        dirs += [pkg / "LocalCache" / "Local" / "EyeWithAIPower" / "blender" for pkg in _store_packages()]
        found = []
        for d in dirs:
            for f in d.glob("*.json") if d.is_dir() else []:
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                    if psutil.pid_exists(int(data.get("pid", -1))):
                        found.append(data)
                    else:
                        f.unlink(missing_ok=True)
                except (OSError, ValueError):
                    continue
        return found

    async def connect(self) -> bool:
        """Probes known ports in parallel (a refused localhost connect takes ~2 s on Windows); the first in order that answers wins."""
        ports = [i["port"] for i in self.discover_instances() if i.get("port")] + [self.port] + BLENDER_PORTS
        order = [p for p in dict.fromkeys(ports) if p != self.port]

        async def probe(port):
            try:
                info = await JsonRpcClient(socket_host=self.host, socket_port=port).call_socket("ping", timeout=3)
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

    async def call(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = 120.0) -> Any:
        try:
            return await self.client.call_socket(method, params, timeout=timeout)
        except BridgeUnavailable:
            if await self.connect():
                return await self.client.call_socket(method, params, timeout=timeout)
            raise BridgeUnavailable("Blender is not connected. Open Blender after installing the bridge from the Setup Wizard.")

    def _cached_detection(self) -> Dict[str, Any]:
        """Install scans touch the disk and every process; health is polled often, so reuse them briefly."""
        now = time.monotonic()
        if getattr(self, "_detect_cache", None) is None or now - self._detect_cache[0] > 20:
            self._detect_cache = (now, self.detect_blender_installation())
        return self._detect_cache[1]

    async def check_health(self) -> Dict[str, Any]:
        # Nothing to probe if the app isn't running and nothing announced itself (saves a slow refused connect).
        connected = await self.connect() if (self._processes() or self.discover_instances()) else False
        if not connected:
            self.info = None
        info = self.info or {}
        return {
            "connected": connected,
            "port": self.port,
            "blender_info": info or None,
            "detection": self._cached_detection(),
            "addon_outdated": connected and info.get("bridge_version") != CURRENT_ADDON_VERSION,
            "status_message": (f"Connected to Blender {info.get('blender_version', '')} on port {self.port}"
                               if connected else "Blender bridge not connected"),
        }

    async def test_bridge(self) -> Dict[str, Any]:
        health = await self.check_health()
        if not health["connected"]:
            return {"success": False, "details": health,
                    "message": "Blender bridge not reachable. Install it from the Setup Wizard, then open (or restart) Blender."}
        info = health["blender_info"]
        return {"success": True, "version_info": info, "port": self.port,
                "message": f"Talking to Blender {info.get('blender_version')} ({info.get('object_count')} objects, file {info.get('file')})."}
