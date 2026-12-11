bl_info = {
    "name": "Eye With AI Power Bridge",
    "author": "Eye With AI Power",
    "version": (2, 0, 0),
    "blender": (2, 80, 0),
    "location": "View3D > Sidebar > Eye AI",
    "description": "Lets the Eye With AI Power desktop app inspect and edit this Blender scene (local connections only)",
    "category": "Development",
}

# Works on Blender 2.80 through 5.x. The server thread only parses JSON; every bpy call
# runs on Blender's main thread through a timer-driven queue.

import base64
import contextlib
import io
import json
import math
import os
import queue
import socket
import tempfile
import threading
import traceback

import bpy

BRIDGE_VERSION = "2.0.0"
CANDIDATE_PORTS = (9876, 9877, 9878, 9879, 9880)
MAIN_THREAD_TIMEOUT = 120.0

_state = {"running": False, "port": None, "socket": None, "requests": 0, "last_error": "", "discovery_file": None}
_jobs = queue.Queue()


# ---------------------------------------------------------------- main-thread plumbing

def process_queue():
    """Runs queued tool calls on the main thread. Registered as a persistent timer."""
    while True:
        try:
            func, holder, done = _jobs.get_nowait()
        except queue.Empty:
            break
        try:
            holder["value"] = func()
        except Exception as e:  # reported back to the caller
            holder["error"] = e
            holder["trace"] = traceback.format_exc()
        finally:
            done.set()
    return 0.05


def run_on_main_thread(func):
    holder, done = {}, threading.Event()
    _jobs.put((func, holder, done))
    if not done.wait(MAIN_THREAD_TIMEOUT):
        raise RuntimeError("Blender's main thread did not respond in time (is a modal operation or dialog open?)")
    if "error" in holder:
        raise holder["error"]
    return holder.get("value")


class ToolError(Exception):
    """A clean, user-readable failure."""


def _view3d_override():
    """Context with a 3D viewport, which many operators need when called from a timer."""
    wm = bpy.context.window_manager
    for window in getattr(wm, "windows", []):
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                region = next((r for r in area.regions if r.type == "WINDOW"), None)
                return {"window": window, "screen": window.screen, "area": area, "region": region,
                        "scene": bpy.context.scene, "view_layer": bpy.context.view_layer}
    return {}


@contextlib.contextmanager
def _ctx(**extra):
    override = dict(_view3d_override(), **extra)
    if hasattr(bpy.context, "temp_override"):  # Blender 3.2+
        with bpy.context.temp_override(**override):
            yield None
    else:
        yield override  # older Blender: pass as the first operator argument


def _op(op, **kwargs):
    """Calls an operator with a viewport context on any Blender version."""
    with _ctx() as legacy:
        return op(legacy, **kwargs) if legacy else op(**kwargs)


# ---------------------------------------------------------------- helpers

def _obj(name, required=True):
    if not name:
        obj = bpy.context.view_layer.objects.active
        if obj is None and required:
            raise ToolError("No object name given and nothing is active")
        return obj
    obj = bpy.data.objects.get(name)
    if obj is None:
        lowered = {o.name.lower(): o for o in bpy.data.objects}
        obj = lowered.get(name.lower())
    if obj is None and required:
        similar = [o.name for o in bpy.data.objects if name.lower() in o.name.lower()][:5]
        raise ToolError(f"No object named '{name}'" + (f". Similar: {', '.join(similar)}" if similar else ". Call blender_get_scene to list objects."))
    return obj


def _vec(v, n=3, default=None):
    if v is None:
        return default
    if isinstance(v, (int, float)):
        return [float(v)] * n
    v = [float(x) for x in v]
    return (v + [0.0] * n)[:n]


def _color(v):
    if v is None:
        return None
    if isinstance(v, str):
        h = v.lstrip("#")
        if len(h) not in (6, 8):
            raise ToolError(f"Bad color '{v}'. Use [r,g,b(,a)] in 0-1 or a hex string")
        v = [int(h[i:i + 2], 16) / 255.0 for i in range(0, len(h), 2)]
    v = [float(x) for x in v]
    if any(x > 1.0 for x in v[:3]):
        v = [x / 255.0 for x in v[:3]] + v[3:]
    return (v + [1.0])[:4] if len(v) == 3 else v[:4]


def _round(seq):
    return [round(float(x), 4) for x in seq]


def _select_only(obj):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def _link(obj):
    bpy.context.collection.objects.link(obj)


def _describe(obj):
    d = {
        "name": obj.name,
        "type": obj.type,
        "location": _round(obj.location),
        "rotation_degrees": [round(math.degrees(a), 2) for a in obj.rotation_euler],
        "scale": _round(obj.scale),
        "dimensions": _round(obj.dimensions),
        "parent": obj.parent.name if obj.parent else None,
        "visible": not obj.hide_get() if hasattr(obj, "hide_get") else True,
        "materials": [s.material.name for s in obj.material_slots if s.material],
    }
    if obj.type == "MESH":
        d["vertices"] = len(obj.data.vertices)
        d["faces"] = len(obj.data.polygons)
    if obj.modifiers:
        d["modifiers"] = [f"{m.name} ({m.type})" for m in obj.modifiers]
    return d


# ---------------------------------------------------------------- tools

def get_version(**_):
    active = bpy.context.view_layer.objects.active
    return {
        "status": "connected",
        "bridge_version": BRIDGE_VERSION,
        "blender_version": ".".join(map(str, bpy.app.version)),
        "file": bpy.data.filepath or "(unsaved)",
        "is_dirty": bpy.data.is_dirty,
        "scene_name": bpy.context.scene.name,
        "object_count": len(bpy.context.scene.objects),
        "active_object": active.name if active else None,
        "mode": bpy.context.mode,
        "render_engine": bpy.context.scene.render.engine,
        "port": _state["port"],
    }


def get_scene(limit=300, **_):
    objs = list(bpy.context.scene.objects)
    return {
        "scene": bpy.context.scene.name,
        "frame": bpy.context.scene.frame_current,
        "unit_system": bpy.context.scene.unit_settings.system,
        "objects": [_describe(o) for o in objs[:int(limit)]],
        "truncated": len(objs) > int(limit),
        "collections": [c.name for c in bpy.data.collections],
    }


def get_object(name=None, **_):
    obj = _obj(name)
    d = _describe(obj)
    d["modifiers_detail"] = [{"name": m.name, "type": m.type, "show_viewport": m.show_viewport} for m in obj.modifiers]
    if obj.type == "LIGHT":
        d["light"] = {"type": obj.data.type, "energy": obj.data.energy, "color": _round(obj.data.color)}
    if obj.type == "CAMERA":
        d["camera"] = {"lens": obj.data.lens, "is_scene_camera": bpy.context.scene.camera == obj}
    return d


_PRIMITIVES = {
    "cube": "primitive_cube_add", "sphere": "primitive_uv_sphere_add", "uv_sphere": "primitive_uv_sphere_add",
    "ico_sphere": "primitive_ico_sphere_add", "icosphere": "primitive_ico_sphere_add",
    "cylinder": "primitive_cylinder_add", "cone": "primitive_cone_add", "torus": "primitive_torus_add",
    "plane": "primitive_plane_add", "circle": "primitive_circle_add", "grid": "primitive_grid_add",
    "monkey": "primitive_monkey_add", "suzanne": "primitive_monkey_add",
}


def create_primitive(primitive_type="cube", name=None, location=None, rotation=None, scale=None, size=None, color=None, **kw):
    kind = str(primitive_type).lower().replace(" ", "_").replace("-", "_")
    loc = _vec(location, default=[0.0, 0.0, 0.0])
    if kind in _PRIMITIVES:
        args = {"location": loc}
        if size is not None and kind in ("cube", "plane", "grid", "monkey", "suzanne"):
            args["size"] = float(size)
        elif size is not None and kind in ("sphere", "uv_sphere", "ico_sphere", "icosphere", "cylinder", "cone", "circle"):
            args["radius"] = float(size) / 2.0
        _op(getattr(bpy.ops.mesh, _PRIMITIVES[kind]), **args)
        obj = bpy.context.view_layer.objects.active
    elif kind == "empty":
        obj = bpy.data.objects.new(name or "Empty", None)
        obj.location = loc
        _link(obj)
    elif kind in ("camera",):
        obj = bpy.data.objects.new(name or "Camera", bpy.data.cameras.new(name or "Camera"))
        obj.location = loc
        _link(obj)
        if bpy.context.scene.camera is None:
            bpy.context.scene.camera = obj
    elif kind in ("light", "point_light", "sun", "spot", "area", "point"):
        ltype = {"light": "POINT", "point_light": "POINT", "point": "POINT"}.get(kind, kind.upper())
        data = bpy.data.lights.new(name or f"{ltype.title()} Light", ltype)
        if kw.get("energy") is not None:
            data.energy = float(kw["energy"])
        obj = bpy.data.objects.new(name or data.name, data)
        obj.location = loc
        _link(obj)
    elif kind == "text":
        data = bpy.data.curves.new(name or "Text", "FONT")
        data.body = str(kw.get("text", "Text"))
        obj = bpy.data.objects.new(name or "Text", data)
        obj.location = loc
        _link(obj)
    else:
        raise ToolError(f"Unknown primitive_type '{primitive_type}'. Use cube, sphere, ico_sphere, cylinder, cone, torus, "
                        "plane, circle, grid, monkey, empty, camera, point/sun/spot/area light or text")
    if name:
        obj.name = name
    if rotation is not None:
        obj.rotation_euler = [math.radians(a) for a in _vec(rotation)]
    if scale is not None:
        obj.scale = _vec(scale)
    if color is not None and obj.type in ("MESH", "CURVE", "FONT"):
        set_material(name=obj.name, color=color)
    _select_only(obj)
    return {"success": True, "message": f"Created {obj.type.lower()} '{obj.name}'", **_describe(obj)}


def transform(name=None, location=None, rotation=None, scale=None, rename=None, parent=None, visible=None, **_):
    obj = _obj(name)
    if location is not None:
        obj.location = _vec(location)
    if rotation is not None:
        obj.rotation_euler = [math.radians(a) for a in _vec(rotation)]
    if scale is not None:
        obj.scale = _vec(scale)
    if rename:
        obj.name = rename
    if parent is not None:
        obj.parent = _obj(parent) if parent else None
    if visible is not None:
        obj.hide_set(not visible)
        obj.hide_render = not visible
    return {"success": True, "message": f"Updated '{obj.name}'", **_describe(obj)}


def delete_object(name=None, **_):
    obj = _obj(name)
    label = obj.name
    bpy.data.objects.remove(obj, do_unlink=True)
    return {"success": True, "message": f"Deleted '{label}'"}


_MODIFIERS = {"subdivide": "SUBSURF", "subsurf": "SUBSURF", "bevel": "BEVEL", "solidify": "SOLIDIFY",
              "mirror": "MIRROR", "array": "ARRAY", "decimate": "DECIMATE", "triangulate": "TRIANGULATE",
              "wireframe": "WIREFRAME", "remesh": "REMESH", "weld": "WELD"}


def modify_mesh(name=None, action="smooth", subdivisions=1, apply=False, amount=None, **kw):
    obj = _obj(name)
    action = str(action).lower()
    _select_only(obj)
    if action in ("smooth", "flat"):
        if obj.type != "MESH":
            raise ToolError(f"'{obj.name}' is a {obj.type}, not a mesh")
        for poly in obj.data.polygons:  # data API: no operator context needed
            poly.use_smooth = action == "smooth"
        obj.data.update()
        return {"success": True, "message": f"Shaded '{obj.name}' {action}"}
    if action not in _MODIFIERS:
        raise ToolError(f"Unknown action '{action}'. Use smooth, flat or one of: {', '.join(sorted(_MODIFIERS))}")
    mod = obj.modifiers.new(name=action.title(), type=_MODIFIERS[action])
    if mod.type == "SUBSURF":
        mod.levels = int(subdivisions)
        mod.render_levels = int(subdivisions)
    elif mod.type == "BEVEL" and amount is not None:
        mod.width = float(amount)
    elif mod.type == "SOLIDIFY" and amount is not None:
        mod.thickness = float(amount)
    elif mod.type == "DECIMATE" and amount is not None:
        mod.ratio = float(amount)
    elif mod.type == "ARRAY" and amount is not None:
        mod.count = int(amount)
    applied = False
    kind = mod.type.lower()
    if apply:
        with _ctx(object=obj, active_object=obj) as legacy:
            if legacy:
                bpy.ops.object.modifier_apply(legacy, modifier=mod.name)
            else:
                bpy.ops.object.modifier_apply(modifier=mod.name)
        applied = True
    return {"success": True, "message": f"{'Applied' if applied else 'Added'} {kind} on '{obj.name}'",
            "modifier": None if applied else mod.name}


def center_pivot(name=None, mode="bounds", **_):
    obj = _obj(name)
    _select_only(obj)
    center = "BOUNDS" if str(mode).lower() == "bounds" else "MEDIAN"
    with _ctx(object=obj, active_object=obj, selected_objects=[obj], selected_editable_objects=[obj]) as legacy:
        if legacy:
            bpy.ops.object.origin_set(legacy, type="ORIGIN_GEOMETRY", center=center)
        else:
            bpy.ops.object.origin_set(type="ORIGIN_GEOMETRY", center=center)
    return {"success": True, "message": f"Centered the origin of '{obj.name}'", "location": _round(obj.location)}


def _bsdf_input(bsdf, *names):
    for n in names:  # input names changed in Blender 4.0 (e.g. "Emission" -> "Emission Color")
        if n in bsdf.inputs:
            return bsdf.inputs[n]
    return None


def set_material(name=None, color=None, metallic=None, roughness=None, emission=None, emission_strength=None,
                 alpha=None, material_name=None, **_):
    obj = _obj(name)
    if not hasattr(obj.data, "materials"):
        raise ToolError(f"'{obj.name}' ({obj.type}) can't hold materials")
    mat_name = material_name or f"{obj.name}_Mat"
    mat = bpy.data.materials.get(mat_name) or bpy.data.materials.new(mat_name)
    mat.use_nodes = True
    bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    rgba = _color(color)
    if bsdf is not None:
        if rgba is not None:
            _bsdf_input(bsdf, "Base Color").default_value = rgba
        if metallic is not None:
            _bsdf_input(bsdf, "Metallic").default_value = float(metallic)
        if roughness is not None:
            _bsdf_input(bsdf, "Roughness").default_value = float(roughness)
        if emission is not None:
            inp = _bsdf_input(bsdf, "Emission Color", "Emission")
            if inp is not None:
                inp.default_value = _color(emission)
            strength = _bsdf_input(bsdf, "Emission Strength")
            if strength is not None:
                strength.default_value = float(emission_strength if emission_strength is not None else 1.0)
        if alpha is not None:
            _bsdf_input(bsdf, "Alpha").default_value = float(alpha)
            if hasattr(mat, "blend_method") and float(alpha) < 1.0:
                try:
                    mat.blend_method = "BLEND"
                except Exception:
                    pass
    if rgba is not None:
        mat.diffuse_color = rgba  # viewport solid-mode color
    if obj.data.materials:
        obj.data.materials[0] = mat
    else:
        obj.data.materials.append(mat)
    return {"success": True, "message": f"Applied material '{mat.name}' to '{obj.name}'", "material": mat.name}


def export_asset(filepath=None, format="fbx", objects=None, **_):
    if not filepath:
        raise ToolError("Missing 'filepath' (absolute path, e.g. inside your Unity project's Assets folder)")
    fmt = str(format).lower().lstrip(".")
    path = os.path.abspath(os.path.expanduser(filepath))
    if not os.path.splitext(path)[1]:
        path += {"gltf": ".gltf", "glb": ".glb", "obj": ".obj"}.get(fmt, ".fbx")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    targets = [_obj(n) for n in objects] if objects else [o for o in bpy.context.selected_objects] or list(bpy.context.scene.objects)
    for o in bpy.context.view_layer.objects:
        o.select_set(o in targets)
    if fmt == "fbx":
        # Settings that import into Unity at the right scale and orientation.
        _op(bpy.ops.export_scene.fbx, filepath=path, use_selection=True, apply_scale_options="FBX_SCALE_ALL",
            axis_forward="-Z", axis_up="Y", apply_unit_scale=True, bake_space_transform=True)
    elif fmt in ("gltf", "glb"):
        _op(bpy.ops.export_scene.gltf, filepath=path, use_selection=True,
            export_format="GLB" if fmt == "glb" else "GLTF_SEPARATE")
    elif fmt == "obj":
        if hasattr(bpy.ops.wm, "obj_export"):  # Blender 3.2+
            _op(bpy.ops.wm.obj_export, filepath=path, export_selected_objects=True)
        else:
            _op(bpy.ops.export_scene.obj, filepath=path, use_selection=True)
    else:
        raise ToolError(f"Unsupported export format '{format}'. Use fbx, glb, gltf or obj")
    return {"success": True, "message": f"Exported {len(targets)} object(s) to {path}", "filepath": path, "format": fmt}


def render_viewport(max_size=960, **_):
    scene = bpy.context.scene
    tmp = os.path.join(tempfile.gettempdir(), f"eye_blender_preview_{os.getpid()}.png")
    render = scene.render
    saved = (render.filepath, render.image_settings.file_format, render.resolution_percentage)
    try:
        render.filepath = tmp
        render.image_settings.file_format = "PNG"
        longest = max(render.resolution_x, render.resolution_y)
        render.resolution_percentage = max(5, min(100, int(100 * float(max_size) / longest)))
        if not bpy.app.background and _view3d_override():  # fast viewport snapshot, needs a window
            _op(bpy.ops.render.opengl, write_still=True)
        else:  # background Blender: real render
            if scene.camera is None:
                raise ToolError("The scene has no camera to render from")
            bpy.ops.render.render(write_still=True)
        with open(tmp, "rb") as f:
            data = f.read()
    finally:
        render.filepath, render.image_settings.file_format, render.resolution_percentage = saved
        if os.path.exists(tmp):
            os.remove(tmp)
    return {"success": True, "mimeType": "image/png", "imageBase64": base64.b64encode(data).decode("ascii")}


def save_file(filepath=None, **_):
    if filepath:
        path = os.path.abspath(os.path.expanduser(filepath))
        if not path.endswith(".blend"):
            path += ".blend"
        bpy.ops.wm.save_as_mainfile(filepath=path)
    elif bpy.data.filepath:
        bpy.ops.wm.save_mainfile()
    else:
        raise ToolError("This file was never saved. Pass 'filepath' (absolute path ending in .blend)")
    return {"success": True, "message": f"Saved {bpy.data.filepath}"}


def run_python(code=None, **_):
    """Runs a Python snippet inside Blender. The desktop app only exposes this when the user allows code execution."""
    if not code:
        raise ToolError("Missing 'code'")
    out = io.StringIO()
    scope = {"bpy": bpy, "math": math, "result": None}
    with contextlib.redirect_stdout(out):
        exec(compile(code, "<eye-agent>", "exec"), scope)
    return {"success": True, "stdout": out.getvalue()[-8000:], "result": repr(scope.get("result"))[:4000]}


TOOLS = {
    "ping": (get_version, "Blender version, open file, scene, active object and mode"),
    "blender_get_version": (get_version, "Blender version, open file, scene, active object and mode"),
    "blender_get_scene": (get_scene, "All objects with type, transform, dimensions and materials"),
    "blender_get_object": (get_object, "Details of one object (name)"),
    "blender_create_primitive": (create_primitive, "Create cube, sphere, ico_sphere, cylinder, cone, torus, plane, circle, grid, monkey, empty, camera, light or text (name, location, rotation in degrees, scale, size, color)"),
    "blender_transform": (transform, "Move, rotate (degrees), scale, rename, re-parent or hide an object"),
    "blender_delete_object": (delete_object, "Delete an object"),
    "blender_modify_mesh": (modify_mesh, "Shade smooth/flat, or add a modifier: subdivide, bevel, solidify, mirror, array, decimate, triangulate, wireframe, remesh, weld (amount, apply)"),
    "blender_center_pivot": (center_pivot, "Move the object's origin to its geometry center"),
    "blender_set_material": (set_material, "Principled material: color, metallic, roughness, emission, alpha"),
    "blender_export_asset": (export_asset, "Export objects to FBX (Unity-ready axes and scale), GLB, glTF or OBJ"),
    "blender_render_viewport": (render_viewport, "Image of the viewport (or a camera render in background mode) as base64 PNG"),
    "blender_save_file": (save_file, "Save the .blend file (filepath for unsaved files)"),
    "blender_run_python": (run_python, "Run a Python snippet with bpy available; print() output is returned"),
}


def dispatch(line):
    req_id = None
    try:
        req = json.loads(line)
        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}
        _state["requests"] += 1
        if method == "tools/list":
            result = {"tools": [{"name": k, "description": v[1]} for k, v in TOOLS.items() if k != "ping"]}
        elif method in TOOLS:
            func = TOOLS[method][0]
            result = run_on_main_thread(lambda: func(**params))
        else:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unknown method '{method}'. Call tools/list."}}
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    except ToolError as e:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32001, "message": str(e)}}
    except TypeError as e:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": f"Bad arguments: {e}"}}
    except Exception as e:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32603, "message": f"{type(e).__name__}: {e}"}}


# ---------------------------------------------------------------- server

def _discovery_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "EyeWithAIPower", "blender")


def _write_discovery():
    try:
        os.makedirs(_discovery_dir(), exist_ok=True)
        path = os.path.join(_discovery_dir(), f"{os.getpid()}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "port": _state["port"], "blender_version": ".".join(map(str, bpy.app.version)),
                       "bridge_version": BRIDGE_VERSION}, f)  # no bpy.data here: it's restricted during register()
        _state["discovery_file"] = path
    except Exception as e:
        print(f"[EyeWithAIPower] Could not write discovery file: {e}")


def _client_thread(conn):
    buf = b""
    try:
        conn.settimeout(None)
        while _state["running"]:
            chunk = conn.recv(65536)
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                if line.strip():
                    reply = json.dumps(dispatch(line.decode("utf-8"))) + "\n"
                    conn.sendall(reply.encode("utf-8"))
    except OSError:
        pass
    finally:
        conn.close()


def _accept_loop(sock):
    while _state["running"]:
        try:
            conn, _ = sock.accept()
        except socket.timeout:
            continue
        except OSError:
            break
        threading.Thread(target=_client_thread, args=(conn,), daemon=True).start()


def start_server():
    if _state["running"]:
        return True
    for port in CANDIDATE_PORTS:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", port))  # loopback only
            sock.listen(8)
        except OSError as e:
            sock.close()
            _state["last_error"] = f"port {port}: {e}"
            continue
        sock.settimeout(1.0)
        _state.update(running=True, port=port, socket=sock, last_error="")
        threading.Thread(target=_accept_loop, args=(sock,), daemon=True).start()
        if not bpy.app.timers.is_registered(process_queue):
            bpy.app.timers.register(process_queue, persistent=True)
        _write_discovery()
        print(f"[EyeWithAIPower] Blender bridge listening on 127.0.0.1:{port}")
        return True
    print(f"[EyeWithAIPower] Could not start the bridge: {_state['last_error']}")
    return False


def stop_server():
    _state["running"] = False
    if _state["socket"] is not None:
        try:
            _state["socket"].close()
        except OSError:
            pass
        _state["socket"] = None
    if _state["discovery_file"] and os.path.exists(_state["discovery_file"]):
        try:
            os.remove(_state["discovery_file"])
        except OSError:
            pass


# ---------------------------------------------------------------- UI

class EYE_PT_BridgePanel(bpy.types.Panel):
    bl_label = "Eye With AI Power"
    bl_idname = "EYE_PT_bridge_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Eye AI"

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        if _state["running"]:
            box.label(text=f"Listening on port {_state['port']}", icon="CHECKMARK")
            box.label(text=f"Requests: {_state['requests']}")
            layout.operator("eye.stop_bridge", text="Stop Bridge", icon="PAUSE")
        else:
            box.label(text="Bridge stopped", icon="CANCEL")
            if _state["last_error"]:
                box.label(text=_state["last_error"][:60])
            layout.operator("eye.start_bridge", text="Start Bridge", icon="PLAY")


class EYE_OT_StartBridge(bpy.types.Operator):
    bl_idname = "eye.start_bridge"
    bl_label = "Start Eye Bridge"

    def execute(self, context):
        return {"FINISHED"} if start_server() else {"CANCELLED"}


class EYE_OT_StopBridge(bpy.types.Operator):
    bl_idname = "eye.stop_bridge"
    bl_label = "Stop Eye Bridge"

    def execute(self, context):
        stop_server()
        return {"FINISHED"}


classes = (EYE_PT_BridgePanel, EYE_OT_StartBridge, EYE_OT_StopBridge)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    if not bpy.app.background:  # command-line renders shouldn't open a port
        start_server()


def unregister():
    stop_server()
    if bpy.app.timers.is_registered(process_queue):
        bpy.app.timers.unregister(process_queue)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()
