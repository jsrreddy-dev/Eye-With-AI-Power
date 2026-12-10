"""Live check of the Blender add-on. Run inside Blender:
    blender -b --factory-startup --python backend/tests/blender_live_check.py [-- results.txt]
Background Blender has no event loop, so this script drains the bridge's queue itself
while a worker thread talks to the socket like the desktop app does."""
import json
import os
import socket
import sys
import threading
import time
import importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
ADDON = os.path.join(HERE, "..", "engine_bridges", "blender", "eye_blender_addon.py")
spec = importlib.util.spec_from_file_location("eye_blender_addon", ADDON)
addon = importlib.util.module_from_spec(spec)
spec.loader.exec_module(addon)
addon.register()
addon.start_server()  # register() skips this in background mode

results, failures = [], []
EXPORT = os.path.join(os.environ.get("TEMP", "/tmp"), "eye_bridge_check", "monkey.fbx")


def call(method, params=None):
    with socket.create_connection(("127.0.0.1", addon._state["port"]), timeout=60) as s:
        s.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}) + "\n").encode())
        data = b""
        while not data.endswith(b"\n"):
            data += s.recv(1 << 20)
    return json.loads(data)


# Store builds of Blender have no console and drop env vars; pass a log file after "--".
LOG_PATH = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv[:-1] else os.environ.get("EYE_CHECK_OUT")


def log(text):
    print(text)
    if LOG_PATH:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def expect(method, params=None, ok=True):
    r = call(method, params)
    good = ("result" in r) == ok
    (results if good else failures).append(method)
    log(("PASS " if good else "FAIL ") + method + " -> " + json.dumps(r.get("result", r.get("error")))[:160])
    return r


def worker():
    try:
        expect("ping")
        expect("blender_create_primitive", {"primitive_type": "monkey", "name": "Suzy", "location": [1, 2, 0], "color": "#3399ff"})
        expect("blender_create_primitive", {"primitive_type": "sun", "name": "Key", "energy": 3})
        expect("blender_create_primitive", {"primitive_type": "torus", "name": "Ring", "size": 2})
        expect("blender_modify_mesh", {"name": "Suzy", "action": "smooth"})
        expect("blender_modify_mesh", {"name": "Suzy", "action": "subdivide", "subdivisions": 1, "apply": True})
        expect("blender_modify_mesh", {"name": "Ring", "action": "bevel", "amount": 0.05})
        expect("blender_center_pivot", {"name": "Suzy"})
        expect("blender_set_material", {"name": "Suzy", "color": [1, 0.5, 0], "metallic": 0.8, "roughness": 0.2, "emission": [1, 0, 0]})
        expect("blender_transform", {"name": "Ring", "rotation": [90, 0, 0], "rename": "Ring2"})
        expect("blender_get_object", {"name": "Ring2"})
        expect("blender_get_scene")
        expect("blender_export_asset", {"filepath": EXPORT, "format": "fbx", "objects": ["Suzy"]})
        expect("blender_export_asset", {"filepath": EXPORT.replace(".fbx", ".glb"), "format": "glb", "objects": ["Suzy"]})
        expect("blender_render_viewport", {"max_size": 200})
        expect("blender_run_python", {"code": "print(len(bpy.data.objects)); result = 42"})
        expect("blender_delete_object", {"name": "Nope"}, ok=False)
        expect("blender_create_primitive", {"primitive_type": "blob"}, ok=False)
        expect("blender_delete_object", {"name": "Key"})
        expect("tools/list")
    except Exception as e:
        failures.append(f"crash: {e!r}")
        log("CRASH " + repr(e))


t = threading.Thread(target=worker, daemon=True)
t.start()
deadline = time.time() + 300
while t.is_alive() and time.time() < deadline:
    addon.process_queue()
    time.sleep(0.02)
addon.unregister()
log(f"SUMMARY blender={'.'.join(map(str, __import__('bpy').app.version))} passed={len(results)} failed={len(failures)} {failures}")
sys.exit(1 if failures or t.is_alive() else 0)
