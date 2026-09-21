import os
import shutil
import logging
from typing import Dict, Any, List, Optional
import psutil
from .client import JsonRpcClient

logger = logging.getLogger("unity_bridge")

DEFAULT_UNITY_PORTS = [8080, 8090, 7890]

class UnityBridge:
    """Manages connection, health diagnostics, tool dispatch, and setup wizard for Unity 6."""

    def __init__(self, port: int = 8080):
        self.port = port
        self.client = JsonRpcClient(http_url=f"http://localhost:{port}/mcp")
        self.last_connected_version: Optional[str] = None

    def detect_unity_installation(self) -> Dict[str, Any]:
        """Detects installed Unity versions and running processes."""
        installed_versions = []
        standard_paths = [
            r"C:\Program Files\Unity\Hub\Editor",
            r"C:\Program Files (x86)\Unity\Hub\Editor"
        ]
        for p in standard_paths:
            if os.path.isdir(p):
                for item in os.listdir(p):
                    editor_exe = os.path.join(p, item, "Editor", "Unity.exe")
                    if os.path.exists(editor_exe) or os.path.isdir(os.path.join(p, item)):
                        installed_versions.append({
                            "version": item,
                            "path": os.path.join(p, item),
                            "executable": editor_exe if os.path.exists(editor_exe) else None,
                            "is_unity_6": "6000" in item or "6." in item
                        })

        # Process check
        running_unity = False
        running_hub = False
        process_details = []

        for proc in psutil.process_iter(['pid', 'name', 'exe']):
            try:
                name = (proc.info['name'] or "").lower()
                if "unity hub" in name:
                    running_hub = True
                elif name == "unity.exe" or (name.startswith("unity") and not "hub" in name and not "crash" in name and not "licens" in name):
                    running_unity = True
                    process_details.append({
                        "pid": proc.info['pid'],
                        "name": proc.info['name'],
                        "exe": proc.info['exe']
                    })
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        return {
            "installed_versions": installed_versions,
            "has_unity_6_installed": any(v.get("is_unity_6") for v in installed_versions),
            "is_unity_editor_running": running_unity,
            "is_unity_hub_running": running_hub,
            "running_processes": process_details
        }

    async def check_health(self) -> Dict[str, Any]:
        """Runs a complete diagnostic check on the Unity MCP bridge."""
        detection = self.detect_unity_installation()
        connected = False
        active_port = self.port
        project_data = None

        # Check default port first, then fallbacks
        ports_to_test = [self.port] + [p for p in DEFAULT_UNITY_PORTS if p != self.port]
        for p in ports_to_test:
            test_client = JsonRpcClient(http_url=f"http://localhost:{p}/")
            try:
                # Try pinging via HTTP GET / JSON-RPC
                res = await test_client.call_http("ping", timeout=1.5)
                if res:
                    connected = True
                    active_port = p
                    self.port = p
                    self.client = JsonRpcClient(http_url=f"http://localhost:{p}/mcp")
                    project_data = res
                    break
            except Exception:
                continue

        return {
            "connected": connected,
            "active_port": active_port,
            "detection": detection,
            "project_info": project_data,
            "status_message": (
                f"Connected to Unity ({project_data.get('unityVersion', '6')}) on port {active_port}"
                if connected else "Unity MCP Bridge disconnected"
            )
        }

    async def test_bridge(self) -> Dict[str, Any]:
        """
        Explicitly tests the Unity MCP Bridge when requested by user without creating any objects.
        Queries hierarchy and engine status cleanly.
        """
        health = await self.check_health()
        if not health["connected"]:
            return {
                "success": False,
                "message": "Unity MCP Bridge is not reachable. Ensure Unity Editor is open and EyeMCPBridge is listening.",
                "port": health.get("active_port", self.port),
                "details": health
            }

        try:
            # Query scene hierarchy to verify bidirectional JSON-RPC communication
            hierarchy = await self.get_hierarchy()
            root_count = len(hierarchy.get("rootObjects", [])) if isinstance(hierarchy, dict) else 0
            scene_name = hierarchy.get("sceneName", "Active Scene") if isinstance(hierarchy, dict) else "Active Scene"
            return {
                "success": True,
                "message": f"Unity MCP Bridge test PASSED! Verified live communication on port {health['active_port']}.",
                "scene": scene_name,
                "root_objects": root_count,
                "port": health["active_port"],
                "project_info": health.get("project_info")
            }
        except Exception as e:
            return {
                "success": False,
                "message": f"Bridge responded to handshake but query failed: {str(e)}",
                "port": health.get("active_port", self.port),
                "details": health
            }

    def export_bridge_script(self, target_project_path: str) -> Dict[str, Any]:
        """Copies the EyeMCPBridge.cs script directly into target Unity project's Assets/Editor directory."""
        if not os.path.isdir(target_project_path):
            raise ValueError(f"Target directory does not exist: {target_project_path}")

        # Determine target editor folder
        assets_dir = os.path.join(target_project_path, "Assets")
        if not os.path.isdir(assets_dir):
            # Maybe user pointed directly inside Assets or project root
            if os.path.basename(target_project_path).lower() == "assets":
                editor_dir = os.path.join(target_project_path, "Editor")
            else:
                raise ValueError("Could not find 'Assets' folder in specified Unity project path")
        else:
            editor_dir = os.path.join(assets_dir, "Editor")

        os.makedirs(editor_dir, exist_ok=True)
        target_file = os.path.join(editor_dir, "EyeMCPBridge.cs")

        # Source script path
        current_dir = os.path.dirname(os.path.abspath(__file__))
        source_script = os.path.join(os.path.dirname(current_dir), "engine_bridges", "unity", "EyeMCPBridge.cs")

        if not os.path.exists(source_script):
            raise FileNotFoundError(f"Source bridge script not found at {source_script}")

        shutil.copyfile(source_script, target_file)
        return {
            "success": True,
            "exported_to": target_file,
            "message": "EyeMCPBridge.cs exported successfully. Unity will compile it automatically."
        }

    # Tool Dispatches
    async def get_project_version(self) -> Dict[str, Any]:
        return await self.client.call_http("Unity_GetProjectVersion")

    async def get_hierarchy(self) -> Dict[str, Any]:
        return await self.client.call_http("Unity_GetHierarchy")

    async def create_gameobject(self, name: str, primitive_type: str = "Cube", position: Optional[List[float]] = None, rotation: Optional[List[float]] = None, scale: Optional[List[float]] = None, parent_name: Optional[str] = None) -> Dict[str, Any]:
        params = {
            "name": name,
            "primitiveType": primitive_type,
            "position": position or [0.0, 0.0, 0.0],
            "rotation": rotation or [0.0, 0.0, 0.0],
            "scale": scale or [1.0, 1.0, 1.0],
            "parentName": parent_name or ""
        }
        return await self.client.call_http("Unity_CreateGameObject", params)

    async def modify_component(self, target_name: str, component_type: str, action: str = "add", **kwargs) -> Dict[str, Any]:
        params = {
            "targetName": target_name,
            "componentType": component_type,
            "action": action,
            **kwargs
        }
        return await self.client.call_http("Unity_ModifyComponent", params)

    async def add_ui_element(self, element_type: str = "Text", name: Optional[str] = None, text: Optional[str] = None, position: Optional[List[float]] = None, size: Optional[List[float]] = None) -> Dict[str, Any]:
        params = {
            "elementType": element_type,
            "name": name or element_type,
            "text": text or "",
            "position": position or [0.0, 0.0],
            "size": size or [160.0, 40.0]
        }
        return await self.client.call_http("Unity_AddUIElement", params)

    async def read_console_logs(self) -> Dict[str, Any]:
        return await self.client.call_http("Unity_ReadConsoleLogs")

    async def capture_active_view(self) -> Dict[str, Any]:
        return await self.client.call_http("Unity_CaptureActiveView")

    async def set_play_mode(self, play: bool) -> Dict[str, Any]:
        return await self.client.call_http("Unity_SetPlayMode", {"play": play})
