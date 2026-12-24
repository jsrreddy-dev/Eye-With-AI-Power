"""The tools the agent can call: one JSON schema each, shared by every provider adapter.

engine "unity"/"blender" tools are forwarded to the bridge under the same name; "eye" tools run here.
Schemas stick to the JSON-Schema subset every provider accepts (no oneOf, no type arrays)."""
from typing import Any, Dict, List

VEC3 = {"type": "array", "items": {"type": "number"}, "description": "[x, y, z]"}
COLOR = {"type": "array", "items": {"type": "number"}, "description": "RGB or RGBA, 0-1 floats"}
TARGET = {"type": "string", "description": "Object name or hierarchy path such as 'Player/Camera'"}


def _s(props: Dict[str, Any], required: List[str] = ()) -> Dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(required)}


def _str(desc: str, enum: List[str] = None) -> Dict[str, Any]:
    d = {"type": "string", "description": desc}
    if enum:
        d["enum"] = enum
    return d


def _num(desc: str) -> Dict[str, Any]:
    return {"type": "number", "description": desc}


def _bool(desc: str) -> Dict[str, Any]:
    return {"type": "boolean", "description": desc}


TOOLS: List[Dict[str, Any]] = [
    # ---------------- Unity ----------------
    {"name": "Unity_GetProjectVersion", "engine": "unity", "mutates": False,
     "description": "Unity version, project name, active scene, play mode and whether scripts are compiling.",
     "input_schema": _s({})},
    {"name": "Unity_GetHierarchy", "engine": "unity", "mutates": False,
     "description": "GameObject tree of the open scene with positions and component names. Call this before editing a scene.",
     "input_schema": _s({"maxDepth": _num("How deep to descend (default 6)"),
                         "includeComponents": _bool("List component names (default true)")})},
    {"name": "Unity_FindObjects", "engine": "unity", "mutates": False,
     "description": "Find GameObjects by part of their name, by tag, or by component type.",
     "input_schema": _s({"nameContains": _str("Case-insensitive name fragment"), "tag": _str("Tag"),
                         "component": _str("Component type, e.g. Rigidbody"), "limit": _num("Max results")})},
    {"name": "Unity_GetObject", "engine": "unity", "mutates": False,
     "description": "Every serialized property of every component on one GameObject.",
     "input_schema": _s({"target": TARGET}, ["target"])},
    {"name": "Unity_CreateGameObject", "engine": "unity", "mutates": True,
     "description": ("Create a GameObject: a primitive (Cube, Sphere, Capsule, Cylinder, Plane, Quad), an Empty, "
                     "or an instance of a model/prefab asset in the project (asset)."),
     "input_schema": _s({"name": _str("Name"),
                         "asset": _str("Project path of a model or prefab to place instead of a primitive, e.g. Assets/Models/Chair.fbx"),
                         "primitiveType": _str("Shape", ["Cube", "Sphere", "Capsule", "Cylinder", "Plane", "Quad", "Empty"]),
                         "position": VEC3, "rotation": {**VEC3, "description": "Euler angles in degrees"},
                         "scale": VEC3, "parent": _str("Parent object name or path"), "color": COLOR})},
    {"name": "Unity_SetTransform", "engine": "unity", "mutates": True,
     "description": "Move, rotate, scale, rename, re-parent or (de)activate a GameObject.",
     "input_schema": _s({"target": TARGET, "position": VEC3, "rotation": {**VEC3, "description": "Euler degrees"},
                         "scale": VEC3, "local": _bool("Use local space for position/rotation"),
                         "rename": _str("New name"), "parent": _str("New parent; empty string for the scene root"),
                         "active": _bool("Set active state")}, ["target"])},
    {"name": "Unity_DeleteObject", "engine": "unity", "mutates": True,
     "description": "Delete a GameObject (undoable).",
     "input_schema": _s({"target": TARGET}, ["target"])},
    {"name": "Unity_ModifyComponent", "engine": "unity", "mutates": True,
     "description": ("Add a component if missing and set its fields, or remove it. 'properties' maps field names to values; "
                     "both serialized names (m_Mass) and C# property names (mass, useGravity, linearDamping, intensity, "
                     "color, enabled) work. Asset references take an asset path like 'Assets/Mat.mat'."),
     "input_schema": _s({"target": TARGET, "componentType": _str("Component type, e.g. Rigidbody, BoxCollider, Light, AudioSource, or a script class name"),
                         "action": _str("add (default) or remove", ["add", "remove"]),
                         "properties": {"type": "object", "description": "Field name to value"}},
                        ["target", "componentType"])},
    {"name": "Unity_SetMaterialColor", "engine": "unity", "mutates": True,
     "description": "Give an object's renderer its own material in this color (works with URP, HDRP and built-in).",
     "input_schema": _s({"target": TARGET, "color": COLOR}, ["target", "color"])},
    {"name": "Unity_AddUIElement", "engine": "unity", "mutates": True,
     "description": "Add a uGUI control to a Canvas (created with an EventSystem if missing).",
     "input_schema": _s({"elementType": _str("Control", ["Text", "Button", "Image", "RawImage", "Panel", "Slider", "Toggle",
                                                         "InputField", "Dropdown", "Scrollbar", "ScrollView"]),
                         "name": _str("Name"), "text": _str("Label text"), "parent": _str("Parent UI object (default: the Canvas)"),
                         "position": {"type": "array", "items": {"type": "number"}, "description": "[x, y] anchored position in pixels"},
                         "size": {"type": "array", "items": {"type": "number"}, "description": "[width, height] in pixels"},
                         "fontSize": _num("Font size"), "textColor": COLOR, "color": {**COLOR, "description": "Background color"}},
                        ["elementType"])},
    {"name": "Unity_ReadConsoleLogs", "engine": "unity", "mutates": False,
     "description": "Recent Console messages and current compile errors. Pass sinceId (a previous lastId) to get only new ones.",
     "input_schema": _s({"sinceId": _num("Only entries after this id"), "limit": _num("Max entries (default 50)"),
                         "errorsOnly": _bool("Only errors, exceptions and asserts")})},
    {"name": "Unity_ClearConsole", "engine": "unity", "mutates": False,
     "description": "Clear the Unity Console.", "input_schema": _s({})},
    {"name": "Unity_CaptureActiveView", "engine": "unity", "mutates": False, "image": True,
     "description": "Picture of the Scene view or the Game camera so you can check your work visually.",
     "input_schema": _s({"view": _str("Which view", ["scene", "game"]), "maxSize": _num("Longest side in pixels (default 768)")})},
    {"name": "Unity_SetPlayMode", "engine": "unity", "mutates": True,
     "description": "Enter or exit Play mode, or pause it.",
     "input_schema": _s({"play": _bool("true to play, false to stop"), "pause": _bool("Pause state")})},
    {"name": "Unity_SaveScene", "engine": "unity", "mutates": True,
     "description": "Save the open scene (path needed only for an untitled scene, e.g. Assets/Scenes/Level1.unity).",
     "input_schema": _s({"path": _str("Asset path ending in .unity")})},
    {"name": "Unity_OpenScene", "engine": "unity", "mutates": True,
     "description": "Open a scene asset. Fails if the current scene has unsaved changes unless discardChanges is true.",
     "input_schema": _s({"path": _str("Asset path ending in .unity"), "additive": _bool("Open alongside the current scene"),
                         "discardChanges": _bool("Drop unsaved changes in the current scene")}, ["path"])},
    {"name": "Unity_NewScene", "engine": "unity", "mutates": True,
     "description": "Create a new unsaved scene (with camera and light unless empty).",
     "input_schema": _s({"empty": _bool("No default camera and light"), "discardChanges": _bool("Drop unsaved changes")})},
    {"name": "Unity_SelectObject", "engine": "unity", "mutates": False,
     "description": "Select an object and frame it in the Scene view.",
     "input_schema": _s({"target": TARGET}, ["target"])},
    {"name": "Unity_ExecuteMenuItem", "engine": "unity", "mutates": True,
     "description": "Run an editor menu command by path, e.g. 'GameObject/Align With View'.",
     "input_schema": _s({"menuPath": _str("Menu path")}, ["menuPath"])},
    {"name": "Unity_CreateScript", "engine": "unity", "mutates": True, "code": True,
     "description": ("Write a C# script under Assets/ and let Unity compile it. Afterwards call Unity_ReadConsoleLogs "
                     "with errorsOnly to check for compile errors before attaching it with Unity_ModifyComponent."),
     "input_schema": _s({"path": _str("e.g. Assets/Scripts/Spinner.cs"), "contents": _str("Full C# source"),
                         "overwrite": _bool("Replace an existing file")}, ["path", "contents"])},
    {"name": "Unity_RefreshAssets", "engine": "unity", "mutates": False,
     "description": "Make Unity import files changed on disk (e.g. a model exported from Blender).", "input_schema": _s({})},
    {"name": "Unity_Undo", "engine": "unity", "mutates": True,
     "description": "Undo the last editor action.", "input_schema": _s({})},

    # ---------------- Blender ----------------
    {"name": "blender_get_version", "engine": "blender", "mutates": False,
     "description": "Blender version, open file, scene name, active object and mode.", "input_schema": _s({})},
    {"name": "blender_get_scene", "engine": "blender", "mutates": False,
     "description": "All objects in the Blender scene with type, transform, size and materials.", "input_schema": _s({})},
    {"name": "blender_get_object", "engine": "blender", "mutates": False,
     "description": "Details of one Blender object incl. modifiers.", "input_schema": _s({"name": _str("Object name")}, ["name"])},
    {"name": "blender_create_primitive", "engine": "blender", "mutates": True,
     "description": "Add an object to the Blender scene.",
     "input_schema": _s({"primitive_type": _str("Kind", ["cube", "sphere", "ico_sphere", "cylinder", "cone", "torus", "plane",
                                                         "circle", "grid", "monkey", "empty", "camera", "point", "sun",
                                                         "spot", "area", "text"]),
                         "name": _str("Name"), "location": VEC3, "rotation": {**VEC3, "description": "Euler degrees"},
                         "scale": VEC3, "size": _num("Overall size in meters"), "color": COLOR,
                         "energy": _num("Light power (lights only)"), "text": _str("Body (text objects only)")},
                        ["primitive_type"])},
    {"name": "blender_transform", "engine": "blender", "mutates": True,
     "description": "Move, rotate (degrees), scale, rename, re-parent or hide a Blender object.",
     "input_schema": _s({"name": _str("Object name"), "location": VEC3, "rotation": VEC3, "scale": VEC3,
                         "rename": _str("New name"), "parent": _str("Parent name; empty string clears it"),
                         "visible": _bool("Visibility")}, ["name"])},
    {"name": "blender_delete_object", "engine": "blender", "mutates": True,
     "description": "Delete a Blender object.", "input_schema": _s({"name": _str("Object name")}, ["name"])},
    {"name": "blender_modify_mesh", "engine": "blender", "mutates": True,
     "description": "Shade smooth/flat, or add a modifier (optionally applying it). amount = bevel width, solidify thickness, decimate ratio or array count.",
     "input_schema": _s({"name": _str("Object name"),
                         "action": _str("Operation", ["smooth", "flat", "subdivide", "bevel", "solidify", "mirror", "array",
                                                      "decimate", "triangulate", "wireframe", "remesh", "weld"]),
                         "subdivisions": _num("Subdivision levels"), "amount": _num("Modifier amount"),
                         "apply": _bool("Apply the modifier to the mesh")}, ["name", "action"])},
    {"name": "blender_center_pivot", "engine": "blender", "mutates": True,
     "description": "Move an object's origin to the center of its geometry (do this before exporting to a game engine).",
     "input_schema": _s({"name": _str("Object name")}, ["name"])},
    {"name": "blender_set_material", "engine": "blender", "mutates": True,
     "description": "Principled BSDF material on an object.",
     "input_schema": _s({"name": _str("Object name"), "color": COLOR, "metallic": _num("0-1"), "roughness": _num("0-1"),
                         "emission": COLOR, "emission_strength": _num("Glow strength"), "alpha": _num("Opacity 0-1"),
                         "material_name": _str("Material name to create or reuse")}, ["name"])},
    {"name": "blender_export_asset", "engine": "blender", "mutates": True,
     "description": ("Export objects to a file. FBX uses Unity's axes and scale; to bring a model into Unity export it "
                     "into the project's Assets folder (from Unity_GetProjectVersion projectPath) and call Unity_RefreshAssets."),
     "input_schema": _s({"filepath": _str("Absolute output path"), "format": _str("Format", ["fbx", "glb", "gltf", "obj"]),
                         "objects": {"type": "array", "items": {"type": "string"}, "description": "Object names (default: selection)"}},
                        ["filepath"])},
    {"name": "blender_render_viewport", "engine": "blender", "mutates": False, "image": True,
     "description": "Picture of the Blender viewport to check your work.",
     "input_schema": _s({"max_size": _num("Longest side in pixels (default 960)")})},
    {"name": "blender_save_file", "engine": "blender", "mutates": True,
     "description": "Save the .blend file (filepath needed only if never saved).",
     "input_schema": _s({"filepath": _str("Absolute path ending in .blend")})},
    {"name": "blender_run_python", "engine": "blender", "mutates": True, "code": True,
     "description": "Run Python inside Blender with bpy imported. print() output is returned; set `result` to return a value.",
     "input_schema": _s({"code": _str("Python source")}, ["code"])},

    # ---------------- Eye (local) ----------------
    {"name": "eye_update_plan", "engine": "eye", "mutates": False,
     "description": ("Show the user your step-by-step checklist. Call it once you have a plan, then again whenever a "
                     "step's status changes. Keep titles short."),
     "input_schema": _s({"steps": {"type": "array", "description": "The whole plan in order", "items": _s({
         "title": _str("Short step title"),
         "status": _str("Step status", ["pending", "in_progress", "done", "failed", "skipped"])}, ["title", "status"])}},
        ["steps"])},
    {"name": "eye_blender_to_unity", "engine": "eye", "needs": ("unity", "blender"), "mutates": True,
     "description": ("Send Blender objects to the open Unity project in one step: exports FBX with Unity's axes into "
                     "the project's Assets, imports it, and (place=true) puts it in the scene. Returns the asset path."),
     "input_schema": _s({"name": _str("Asset file name without extension, e.g. Chair"),
                         "objects": {"type": "array", "items": {"type": "string"}, "description": "Blender object names (default: selection)"},
                         "folder": _str("Folder inside Assets (default Models/FromBlender)"),
                         "place": {"type": "boolean", "description": "Also put it in the Unity scene (default true)"},
                         "position": VEC3},
                        ["name"])},
    {"name": "eye_read_script", "engine": "eye", "needs": ("unity",), "mutates": False,
     "description": "Read a code file of the open Unity project (C#, shader, USS, UXML). Do this before changing or explaining it.",
     "input_schema": _s({"path": _str("e.g. Assets/Scripts/Player.cs, as shown in console errors"),
                         "start_line": _num("First line to return (long files come in parts)")}, ["path"])},
    {"name": "eye_edit_script", "engine": "eye", "needs": ("unity",), "mutates": True, "code": True,
     "description": ("Change part of an existing code file: old_text (copied exactly from eye_read_script, occurring once) "
                     "becomes new_text. The rest of the file stays as it is. Unity then recompiles."),
     "input_schema": _s({"path": _str("e.g. Assets/Scripts/Player.cs"), "old_text": _str("Exact text to replace"),
                         "new_text": _str("Text to put in its place")}, ["path", "old_text", "new_text"])},
    {"name": "eye_list_windows", "engine": "eye", "mutates": False,
     "description": "Titles of the open desktop windows (any app). Use with eye_look_at_window.", "input_schema": _s({})},
    {"name": "eye_look_at_window", "engine": "eye", "mutates": False, "image": True,
     "description": "Screenshot of any open window, matched by part of its title. Read-only: you can look but not click.",
     "input_schema": _s({"title": _str("Part of the window title")}, ["title"])},
]

BY_NAME = {t["name"]: t for t in TOOLS}


def available_tools(unity: bool, blender: bool, allow_code: bool) -> List[Dict[str, Any]]:
    """Tools for this run: only engines that are connected, and code tools only if the user allowed them."""
    out = []
    for t in TOOLS:
        if t["engine"] == "unity" and not unity:
            continue
        if t["engine"] == "blender" and not blender:
            continue
        if "unity" in t.get("needs", ()) and not unity or "blender" in t.get("needs", ()) and not blender:
            continue
        if t.get("code") and not allow_code:
            continue
        out.append(t)
    return out
