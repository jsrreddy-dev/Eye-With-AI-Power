import os
import shutil
import logging
from typing import Dict, Any, List, Optional
import psutil
from .client import JsonRpcClient

logger = logging.getLogger("blender_bridge")

DEFAULT_BLENDER_PORT = 9876

class BlenderBridge:
    """Manages connection, health diagnostics, tool dispatch, and setup for Blender MCP."""

    def __init__(self, host: str = "127.0.0.1", port: int = DEFAULT_BLENDER_PORT):
        self.host = host
        self.port = port
        self.client = JsonRpcClient(socket_host=host, socket_port=port)

    def detect_blender_installation(self) -> Dict[str, Any]:
        """Detects installed Blender versions and running processes."""
        running = False
        process_details = []

        for proc in psutil.process_iter(['pid', 'name', 'exe']):
            try:
                name = (proc.info['name'] or "").lower()
                if "blender" in name:
                    running = True
                    process_details.append({
                        "pid": proc.info['pid'],
                        "name": proc.info['name'],
                        "exe": proc.info['exe']
                    })
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        # Common blender install paths on Windows
        installed_paths = []
        possible_roots = [
            r"C:\Program Files\Blender Foundation",
            r"C:\Program Files (x86)\Blender Foundation",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Blender")
        ]
        for root in possible_roots:
            if os.path.isdir(root):
                for item in os.listdir(root):
                    full = os.path.join(root, item)
                    if os.path.isdir(full):
                        exe = os.path.join(full, "blender.exe")
                        if os.path.exists(exe):
                            installed_paths.append({"path": full, "executable": exe, "version": item})

        return {
            "is_blender_running": running,
            "running_processes": process_details,
            "installed_paths": installed_paths
        }

    async def check_health(self) -> Dict[str, Any]:
        """Checks if Blender MCP bridge socket is reachable and running."""
        detection = self.detect_blender_installation()
        connected = False
        blender_info = None

        try:
            res = await self.client.call_socket("ping", timeout=1.5)
            if res:
                connected = True
                blender_info = res
        except Exception:
            pass

        return {
            "connected": connected,
            "port": self.port,
            "detection": detection,
            "blender_info": blender_info,
            "status_message": (
                f"Connected to Blender ({blender_info.get('blender_version', '')})"
                if connected else "Blender MCP Bridge disconnected"
            )
        }

    async def test_bridge(self) -> Dict[str, Any]:
        """Explicitly tests the Blender MCP Bridge when requested by user without creating any objects."""
        health = await self.check_health()
        if not health["connected"]:
            return {
                "success": False,
                "message": "Blender MCP Bridge is not connected on port 9876. Ensure Blender is running with eye_blender_addon enabled.",
                "details": health
            }
        try:
            ver = await self.get_version()
            return {
                "success": True,
                "message": f"Blender MCP Bridge test PASSED! Verified connection on port {self.port}.",
                "version_info": ver
            }
        except Exception as e:
            return {
                "success": False,
                "message": f"Blender ping passed but version query failed: {str(e)}",
                "details": health
            }

    def export_addon_script(self, target_folder: str) -> Dict[str, Any]:
        """Exports eye_blender_addon.py to target directory for easy installation into Blender."""
        os.makedirs(target_folder, exist_ok=True)
        target_file = os.path.join(target_folder, "eye_blender_addon.py")

        current_dir = os.path.dirname(os.path.abspath(__file__))
        source_script = os.path.join(os.path.dirname(current_dir), "engine_bridges", "blender", "eye_blender_addon.py")

        shutil.copyfile(source_script, target_file)
        return {
            "success": True,
            "exported_to": target_file,
            "message": "eye_blender_addon.py exported. Install in Blender via Edit > Preferences > Add-ons > Install."
        }

    # Tool Dispatches
    async def get_version(self) -> Dict[str, Any]:
        return await self.client.call_socket("blender_get_version")

    async def create_primitive(self, primitive_type: str = "Cube", name: Optional[str] = None, location: Optional[List[float]] = None, scale: Optional[List[float]] = None) -> Dict[str, Any]:
        params = {
            "primitive_type": primitive_type,
            "name": name,
            "location": location or [0.0, 0.0, 0.0],
            "scale": scale or [1.0, 1.0, 1.0]
        }
        return await self.client.call_socket("blender_create_primitive", params)

    async def modify_mesh(self, name: str, action: str = "smooth", subdivisions: int = 1) -> Dict[str, Any]:
        return await self.client.call_socket("blender_modify_mesh", {"name": name, "action": action, "subdivisions": subdivisions})

    async def center_pivot(self, name: Optional[str] = None) -> Dict[str, Any]:
        return await self.client.call_socket("blender_center_pivot", {"name": name})

    async def set_material(self, name: Optional[str] = None, color: Optional[List[float]] = None, metallic: float = 0.0, roughness: float = 0.5) -> Dict[str, Any]:
        params = {
            "name": name,
            "color": color or [0.8, 0.2, 0.2, 1.0],
            "metallic": metallic,
            "roughness": roughness
        }
        return await self.client.call_socket("blender_set_material", params)

    async def export_asset(self, filepath: str, format: str = "fbx") -> Dict[str, Any]:
        return await self.client.call_socket("blender_export_asset", {"filepath": filepath, "format": format})

    async def render_viewport(self) -> Dict[str, Any]:
        return await self.client.call_socket("blender_render_viewport")
