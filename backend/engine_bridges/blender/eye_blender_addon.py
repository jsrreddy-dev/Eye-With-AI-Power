bl_info = {
    "name": "Eye With AI Power - Blender MCP Bridge",
    "author": "Antigravity & jsrreddy-dev",
    "version": (1, 0, 0),
    "blender": (3, 0, 0),
    "location": "View3D > Sidebar > Eye AI Bridge",
    "description": "Exposes Blender tools over JSON-RPC / MCP for autonomous agentic orchestration",
    "category": "Development",
}

import bpy
import json
import socket
import threading
import base64
import os
import tempfile
import traceback

DEFAULT_PORT = 9876
_server_thread = None
_server_running = False
_server_socket = None

def run_in_blender_main_thread(func, *args, **kwargs):
    """Executes a function in Blender's main thread via timer to avoid threading issues."""
    result = {}
    event = threading.Event()

    def timer_callback():
        try:
            result['val'] = func(*args, **kwargs)
        except Exception as e:
            result['err'] = traceback.format_exc()
        finally:
            event.set()
        return None

    bpy.app.timers.register(timer_callback)
    event.wait(timeout=10.0)
    if 'err' in result:
        raise RuntimeError(result['err'])
    return result.get('val')

# --- Tool Implementations ---

def get_blender_version():
    active_obj = bpy.context.active_object
    return {
        "blender_version": ".".join(map(str, bpy.app.version)),
        "scene_name": bpy.context.scene.name,
        "object_count": len(bpy.context.scene.objects),
        "active_object": active_obj.name if active_obj else None,
        "mode": bpy.context.mode,
        "status": "connected"
    }

def create_primitive(primitive_type="Cube", name=None, location=(0,0,0), scale=(1,1,1)):
    pt = primitive_type.lower()
    if pt == "cube":
        bpy.ops.mesh.primitive_cube_add(location=location)
    elif pt in ["sphere", "uv_sphere"]:
        bpy.ops.mesh.primitive_uv_sphere_add(location=location)
    elif pt == "cylinder":
        bpy.ops.mesh.primitive_cylinder_add(location=location)
    elif pt == "plane":
        bpy.ops.mesh.primitive_plane_add(location=location)
    elif pt == "monkey" or pt == "suzanne":
        bpy.ops.mesh.primitive_monkey_add(location=location)
    else:
        bpy.ops.mesh.primitive_cube_add(location=location)

    obj = bpy.context.active_object
    if name:
        obj.name = name
    obj.scale = scale
    return {"success": True, "name": obj.name, "location": list(obj.location)}

def modify_mesh(name, action="smooth", subdivisions=1):
    obj = bpy.data.objects.get(name) or bpy.context.active_object
    if not obj:
        return {"success": False, "error": f"Object {name} not found"}

    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)

    if action == "smooth":
        bpy.ops.object.shade_smooth()
    elif action == "flat":
        bpy.ops.object.shade_flat()
    elif action == "subdivide":
        mod = obj.modifiers.new(name="Subdivision", type='SUBSURF')
        mod.levels = subdivisions
        bpy.ops.object.modifier_apply(modifier=mod.name)

    return {"success": True, "name": obj.name, "action": action}

def center_pivot(name=None):
    obj = bpy.data.objects.get(name) if name else bpy.context.active_object
    if not obj:
        return {"success": False, "error": "No object selected"}
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.origin_set(type='ORIGIN_GEOMETRY', center='BOUNDS')
    return {"success": True, "name": obj.name, "origin": "centered_to_geometry"}

def set_material(name=None, color=(0.8, 0.2, 0.2, 1.0), metallic=0.0, roughness=0.5):
    obj = bpy.data.objects.get(name) if name else bpy.context.active_object
    if not obj:
        return {"success": False, "error": "No object selected"}

    mat = bpy.data.materials.new(name=f"{obj.name}_Mat")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        if len(color) == 3:
            color = (*color, 1.0)
        bsdf.inputs['Base Color'].default_value = color
        if 'Metallic' in bsdf.inputs:
            bsdf.inputs['Metallic'].default_value = metallic
        if 'Roughness' in bsdf.inputs:
            bsdf.inputs['Roughness'].default_value = roughness

    if obj.data.materials:
        obj.data.materials[0] = mat
    else:
        obj.data.materials.append(mat)

    return {"success": True, "object": obj.name, "material": mat.name}

def export_asset(filepath, format="fbx"):
    format = format.lower()
    os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
    if format == "fbx":
        bpy.ops.export_scene.fbx(filepath=filepath, use_selection=True)
    elif format in ["gltf", "glb"]:
        bpy.ops.export_scene.gltf(filepath=filepath, use_selection=True)
    else:
        return {"success": False, "error": f"Unsupported export format: {format}"}
    return {"success": True, "filepath": filepath, "format": format}

def render_viewport_preview():
    temp_path = os.path.join(tempfile.gettempdir(), "eye_blender_preview.png")
    scene = bpy.context.scene
    prev_path = scene.render.filepath
    scene.render.filepath = temp_path
    scene.render.image_settings.file_format = 'PNG'
    bpy.ops.render.opengl(write_still=True)
    scene.render.filepath = prev_path

    if os.path.exists(temp_path):
        with open(temp_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode('utf-8')
        os.remove(temp_path)
        return {"success": True, "imageBase64": b64}
    return {"success": False, "error": "Failed to render preview"}

# --- JSON-RPC Dispatcher ---

def dispatch_command(req_json):
    try:
        data = json.loads(req_json)
        req_id = data.get("id", 1)
        method = data.get("method", "")
        params = data.get("params", {})

        if method in ["ping", "blender_get_version"]:
            result = run_in_blender_main_thread(get_blender_version)
        elif method == "blender_create_primitive":
            result = run_in_blender_main_thread(create_primitive, **params)
        elif method == "blender_modify_mesh":
            result = run_in_blender_main_thread(modify_mesh, **params)
        elif method == "blender_center_pivot":
            result = run_in_blender_main_thread(center_pivot, **params)
        elif method == "blender_set_material":
            result = run_in_blender_main_thread(set_material, **params)
        elif method == "blender_export_asset":
            result = run_in_blender_main_thread(export_asset, **params)
        elif method == "blender_render_viewport":
            result = run_in_blender_main_thread(render_viewport_preview)
        elif method == "tools/list":
            result = {
                "tools": [
                    {"name": "blender_get_version", "description": "Get Blender engine version, scene name, object count"},
                    {"name": "blender_create_primitive", "description": "Create primitives: Cube, UV_Sphere, Cylinder, Plane, Monkey"},
                    {"name": "blender_modify_mesh", "description": "Shade smooth, flat, or subdivide mesh"},
                    {"name": "blender_center_pivot", "description": "Center object origin to geometry bounds"},
                    {"name": "blender_set_material", "description": "Apply Principled BSDF color, metallic, roughness"},
                    {"name": "blender_export_asset", "description": "Export selected 3D mesh to FBX or glTF for Unity"},
                    {"name": "blender_render_viewport", "description": "Render viewport snapshot to base64 PNG"}
                ]
            }
        else:
            return json.dumps({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method {method} not found"}})

        return json.dumps({"jsonrpc": "2.0", "id": req_id, "result": result})
    except Exception as e:
        return json.dumps({"jsonrpc": "2.0", "id": req_id if 'req_id' in locals() else None, "error": {"code": -32603, "message": str(e)}})

# --- Server Thread ---

def server_loop(port):
    global _server_running, _server_socket
    _server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    _server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        _server_socket.bind(('127.0.0.1', port))
        _server_socket.listen(5)
        _server_running = True
        print(f"[EyeWithAIPower] Blender Bridge listening on 127.0.0.1:{port}")

        while _server_running:
            _server_socket.settimeout(1.0)
            try:
                client_sock, addr = _server_socket.accept()
            except socket.timeout:
                continue
            except:
                break

            handle_client(client_sock)
    except Exception as e:
        print(f"[EyeWithAIPower] Blender Bridge error: {e}")
    finally:
        _server_running = False
        if _server_socket:
            try:
                _server_socket.close()
            except:
                pass
            _server_socket = None

def handle_client(sock):
    def worker():
        try:
            buffer = ""
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                buffer += data.decode('utf-8', errors='ignore')
                if "\n" in buffer:
                    lines = buffer.split("\n")
                    buffer = lines[-1]
                    for line in lines[:-1]:
                        if line.strip():
                            resp = dispatch_command(line) + "\n"
                            sock.sendall(resp.encode('utf-8'))
                elif buffer.strip().startswith("{") and buffer.strip().endswith("}"):
                    resp = dispatch_command(buffer) + "\n"
                    sock.sendall(resp.encode('utf-8'))
                    buffer = ""
        except Exception as e:
            pass
        finally:
            sock.close()

    t = threading.Thread(target=worker, daemon=True)
    t.start()

def start_server(port=DEFAULT_PORT):
    global _server_thread, _server_running
    if _server_running:
        return
    _server_thread = threading.Thread(target=server_loop, args=(port,), daemon=True)
    _server_thread.start()

def stop_server():
    global _server_running, _server_socket
    _server_running = False
    if _server_socket:
        try:
            _server_socket.close()
        except:
            pass

# --- Blender UI Panel ---

class EYE_PT_BridgePanel(bpy.types.Panel):
    bl_label = "Eye AI Bridge"
    bl_idname = "EYE_PT_BridgePanel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Eye AI'

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        box.label(text=f"Port: {DEFAULT_PORT}")
        box.label(text="Status: " + ("Running" if _server_running else "Stopped"), 
                  icon='CHECKMARK' if _server_running else 'CANCEL')

        row = layout.row(align=True)
        if not _server_running:
            row.operator("eye.start_bridge", text="Start Bridge", icon='PLAY')
        else:
            row.operator("eye.stop_bridge", text="Stop Bridge", icon='PAUSE')

class EYE_OT_StartBridge(bpy.types.Operator):
    bl_idname = "eye.start_bridge"
    bl_label = "Start Eye Bridge"
    def execute(self, context):
        start_server()
        return {'FINISHED'}

class EYE_OT_StopBridge(bpy.types.Operator):
    bl_idname = "eye.stop_bridge"
    bl_label = "Stop Eye Bridge"
    def execute(self, context):
        stop_server()
        return {'FINISHED'}

classes = (
    EYE_PT_BridgePanel,
    EYE_OT_StartBridge,
    EYE_OT_StopBridge,
)

def register():
    for c in classes:
        bpy.utils.register_class(c)
    # Auto-start on register
    start_server(DEFAULT_PORT)

def unregister():
    stop_server()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)

if __name__ == "__main__":
    register()
