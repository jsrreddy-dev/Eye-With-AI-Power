"""The agent loop: the model sees the engines' state, calls tools, looks at the results, and repeats until done.

Every tool result is real. A disconnected engine or a failed call comes back to the model as an error it can
react to, and the run report says what failed."""
import asyncio
import re
import os
import json
import logging
import time
from typing import Any, Callable, Dict, List, Optional

from ..config import settings_manager
from ..mcp_client.blender_bridge import BlenderBridge
from ..mcp_client.unity_bridge import UnityBridge
from ..providers.manager import ProviderError, provider_manager
from ..watcher.capture import CaptureError, capture_engine
from . import scripts
from .artifacts import artifact_generator
from .tools import BY_NAME, available_tools

logger = logging.getLogger("agent")

MAX_RESULT_CHARS = 20000
HISTORY_KEEP = 6


def _summarize(result: Any) -> str:
    if isinstance(result, dict):
        for key in ("message", "status_message"):
            if isinstance(result.get(key), str):
                return result[key]
        if "rootObjects" in result:
            return f"{len(result['rootObjects'])} root objects in '{result.get('sceneName') or 'Untitled'}'"
        if "objects" in result:
            return f"{len(result['objects'])} objects"
        if "logs" in result:
            errs = len(result.get("compileErrors", []))
            return f"{len(result['logs'])} console entries" + (f", {errs} compile errors" if errs else "")
    text = json.dumps(result, default=str) if not isinstance(result, str) else result
    return text[:160]


def _coerce_args(spec: Dict[str, Any], args: Dict[str, Any]) -> Dict[str, Any]:
    """Undo provider quirks: Gemini sends free-form objects as JSON strings."""
    props = spec["input_schema"].get("properties", {})
    out = {}
    for k, v in args.items():
        if props.get(k, {}).get("type") == "object" and isinstance(v, str):
            try:
                v = json.loads(v)
            except ValueError:
                pass
        out[k] = v
    return out


class AgenticPlanner:
    def __init__(self, unity_bridge: UnityBridge, blender_bridge: BlenderBridge):
        self.unity = unity_bridge
        self.blender = blender_bridge
        self.is_running = False
        self.cancel_requested = False
        self.current_goal = ""
        self.steps: List[Dict[str, Any]] = []   # the model's checklist (eye_update_plan)
        self.execution_log: List[Dict[str, Any]] = []
        self.history: List[Dict[str, str]] = []  # earlier goals in this session, for follow-ups
        self.listeners: List[Callable[[Dict[str, Any]], None]] = []
        self._task: Optional[asyncio.Task] = None
        self._scripts_read: set = set()  # files the model has seen in full this run, so it may replace them

    # ---------- events ----------

    def subscribe(self, callback: Callable[[Dict[str, Any]], None]):
        self.listeners.append(callback)

    def _notify(self, event_type: str, data: Dict[str, Any]):
        evt = {"event": event_type, "timestamp": time.time(), **data}
        for cb in self.listeners:
            try:
                cb(evt)
            except Exception:
                logger.exception("Agent listener failed")

    # ---------- control ----------

    def start(self, goal: str, images: Optional[List[Dict[str, str]]] = None) -> bool:
        """Starts a run in the background. False if one is already running."""
        if self.is_running:
            return False
        self.is_running = True  # set before the task runs so a double click can't start two
        self._task = asyncio.get_running_loop().create_task(self.run_loop(goal, _claimed=True, images=images))
        return True

    def stop(self):
        self.cancel_requested = True
        if self._task and not self._task.done():
            self._task.cancel()

    def reset_history(self):
        self.history.clear()

    # ---------- the loop ----------

    def _system_prompt(self, unity_info, blender_info, allow_code: bool) -> str:
        engines = []
        if unity_info:
            engines.append(f"- Unity {unity_info.get('unityVersion')} with project '{unity_info.get('projectName')}' at "
                           f"{unity_info.get('projectPath')} (scene '{unity_info.get('activeScene') or 'Untitled'}', "
                           f"render pipeline {unity_info.get('renderPipeline')}). Tools start with Unity_.")
        if blender_info:
            engines.append(f"- Blender {blender_info.get('blender_version')} (file {blender_info.get('file')}). Tools start with blender_.")
        if unity_info and blender_info:
            engines.append("- Both are open: to move a model from Blender into Unity use eye_blender_to_unity "
                           "(one call exports, imports and places it).")
        if not engines:
            engines.append("- No engine is connected. You can still look at windows with eye_look_at_window. If the goal "
                           "needs Unity or Blender, say what the user should open and stop.")
        return "\n".join([
            "You are Eye With AI Power, an assistant that builds things inside game engines for the user by calling tools.",
            "Connected right now:",
            *engines,
            "",
            "How to work:",
            "- Look before you change anything: inspect the scene first (Unity_GetHierarchy / blender_get_scene).",
            "- For anything with more than two steps, call eye_update_plan with a short checklist and keep it updated.",
            "- Make the smallest set of changes that achieves the goal. Use clear object names.",
            "- After changes, verify: capture the view (Unity_CaptureActiveView / blender_render_viewport) and, in Unity, "
            "check Unity_ReadConsoleLogs with errorsOnly. Fix what you broke.",
            "- If a tool returns an error, read it and adapt; don't repeat the same failing call.",
            "- Don't save scenes or files unless the user asked to.",
            ("- You may write code. To fix or change an existing script: eye_read_script, then eye_edit_script with the "
             "smallest change, then Unity_ReadConsoleLogs with errorsOnly. Unity_CreateScript is for new scripts." if allow_code else
             "- Writing code is turned off, so you can read scripts (eye_read_script) but not change them. If the goal needs a "
             "code change, explain the exact change and say the user can turn on 'Let the agent write code' in Settings."),
            "- Finish with two or three plain sentences: what you did and anything the user should check. Be honest about failures.",
        ])

    async def run_loop(self, goal: str, _claimed: bool = False, images: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
        if self.is_running and not _claimed:
            return {"success": False, "message": "The agent is already running"}
        self.is_running = True
        self.cancel_requested = False
        self.current_goal = goal
        self.steps, self.execution_log = [], []
        self._scripts_read = set()
        cfg = settings_manager.settings["agent"]
        provider = provider_manager.active()
        started = time.time()
        final_text, outcome = "", "completed"
        new_errors: List[Dict[str, Any]] = []
        undo_point: Optional[Dict[str, Any]] = None
        try:
            self._notify("AGENT_STARTED", {"goal": goal, "provider": provider.get("name"), "model": provider.get("model")})
            self._notify("AGENT_THINKING", {"message": "Checking which engines are connected…"})
            unity_ok, blender_ok = await asyncio.gather(self.unity.connect(), self.blender.connect())
            tools = available_tools(unity_ok, blender_ok, bool(cfg.get("allow_code_execution")))
            allowed = {t["name"] for t in tools}

            console_mark = None
            if unity_ok:
                try:
                    console_mark = (await self.unity.call("Unity_ReadConsoleLogs", {"limit": 1})).get("lastId")
                except Exception:
                    pass
                try:  # bridges before 2.2 don't have it; undo is then just unavailable
                    undo_point = await self.unity.call("Unity_MarkUndoPoint", {})
                except Exception:
                    pass

            system = self._system_prompt(self.unity.info if unity_ok else None, self.blender.info if blender_ok else None,
                                         bool(cfg.get("allow_code_execution")))
            earlier = "".join(f"- {h['goal']} → {h['summary']}\n" for h in self.history[-HISTORY_KEEP:])
            user_text = (f"Earlier in this session:\n{earlier}\n" if earlier else "") + f"Goal: {goal}"
            if images:
                user_text += f"\n\nThe user attached {len(images)} reference image(s)."
            messages: List[Dict[str, Any]] = [{"role": "user", "text": user_text, "images": list(images or [])}]

            max_turns = max(1, int(cfg.get("max_steps", 25)))
            for turn in range(max_turns):
                self._notify("AGENT_THINKING", {"message": f"Thinking (step {turn + 1})…"})
                reply = await provider_manager.complete(system, messages, tools, provider)
                messages.append({"role": "assistant", "text": reply["text"], "tool_calls": reply["tool_calls"],
                                 "raw": reply["raw"], "provider": provider.get("type")})
                if reply["text"] and reply["tool_calls"]:
                    self._notify("AGENT_MESSAGE", {"text": reply["text"]})
                if not reply["tool_calls"]:
                    if reply["stop"] == "pause_turn":
                        continue
                    final_text = reply["text"] or "The AI stopped without saying what it did. Check the steps above, or try again."
                    if reply["stop"] in ("max_tokens", "length"):
                        final_text += " (The reply was cut off.)"
                    break
                results = []
                for call in reply["tool_calls"]:
                    results.append(await self._run_tool(call, allowed, bool(cfg.get("use_vision", True))))
                messages.append({"role": "tool", "results": results})
            else:
                outcome = "step_limit"
                final_text = (f"Stopped after {max_turns} steps without finishing. Raise the step limit in Settings or "
                              "give a narrower goal.")

            if console_mark is not None:
                try:
                    logs = await self.unity.call("Unity_ReadConsoleLogs", {"sinceId": console_mark, "errorsOnly": True, "limit": 20})
                    new_errors = logs.get("logs", []) + [{"type": "CompileError", "message": e} if isinstance(e, str) else e
                                                         for e in logs.get("compileErrors", [])]
                except Exception:
                    pass
        except asyncio.CancelledError:
            outcome, final_text = "cancelled", "Stopped by you."
        except ProviderError as e:
            outcome, final_text = "error", str(e)
        except Exception as e:
            logger.exception("Agent run failed")
            outcome, final_text = "error", f"Unexpected error: {type(e).__name__}: {e}"
        finally:
            self.is_running = False
            self._task = None

        failed = sum(1 for e in self.execution_log if e["status"] == "FAILED")
        changed_unity = any(e["status"] == "SUCCESS" and BY_NAME.get(e["tool"], {}).get("mutates")
                            and (e["tool"].startswith("Unity_") or e["tool"] == "eye_blender_to_unity")
                            for e in self.execution_log)
        summary = {
            "goal": goal, "outcome": outcome, "summary": final_text,
            "tool_calls": len(self.execution_log), "failed_calls": failed,
            "new_console_errors": new_errors[:10], "seconds": round(time.time() - started, 1),
            "provider": provider.get("name"), "model": provider.get("model"),
            "unity_undo": {"group": undo_point.get("group"), "scene": undo_point.get("scene")}
                          if undo_point and changed_unity else None,
        }
        self.history.append({"goal": goal, "summary": final_text[:400]})
        try:
            artifact_generator.write_run(goal, self.steps, self.execution_log, summary)
        except OSError:
            logger.exception("Could not write run report")
        event = {"completed": "AGENT_COMPLETED", "step_limit": "AGENT_COMPLETED",
                 "cancelled": "AGENT_CANCELLED"}.get(outcome, "AGENT_ERROR")
        self._notify(event, {**summary, "message": final_text, "error": final_text if event == "AGENT_ERROR" else None})
        return {"success": outcome == "completed" and failed == 0, **summary, "steps": self.steps, "execution_log": self.execution_log}

    async def _run_tool(self, call: Dict[str, Any], allowed: set, use_vision: bool) -> Dict[str, Any]:
        name, args = call["name"], call.get("args") or {}
        spec = BY_NAME.get(name)
        self._notify("STEP_STARTED", {"call_id": call["id"], "tool": name, "args": args})
        started = time.perf_counter()
        images: List[Dict[str, str]] = []
        try:
            if spec is None or name not in allowed:
                reason = "isn't available right now (its engine isn't connected or code tools are off)" if spec else "doesn't exist"
                raise ValueError(f"Tool '{name}' {reason}.")
            if "__invalid_json__" in args:
                raise ValueError("Your tool arguments were not valid JSON. Send them again.")
            args = _coerce_args(spec, args)
            result = await self._dispatch(spec, args)
            if isinstance(result, dict) and result.get("imageBase64"):
                images.append({"mime": result.pop("mimeType", "image/jpeg"), "data": result.pop("imageBase64")})
            if isinstance(result, dict) and result.get("_image"):
                images.append(result.pop("_image"))
            is_error = isinstance(result, dict) and result.get("success") is False
            content = json.dumps(result, default=str)
        except Exception as e:  # reported to the model, which decides what to do
            is_error, result = True, None
            content = str(e) or type(e).__name__
        if len(content) > MAX_RESULT_CHARS:
            content = content[:MAX_RESULT_CHARS] + f"… (truncated {len(content) - MAX_RESULT_CHARS} chars; ask for less)"
        duration = round((time.perf_counter() - started) * 1000)

        entry = {"tool": name, "args": args, "status": "FAILED" if is_error else "SUCCESS",
                 "summary": content[:300] if is_error else _summarize(result), "duration_ms": duration}
        self.execution_log.append(entry)
        self._notify("STEP_COMPLETED", {"call_id": call["id"], **entry,
                                        "image": images[0] if images else None})
        if images and not use_vision:
            content += " (Screenshot taken but not shown to you: vision is off in Settings.)"
            images = []
        return {"id": call["id"], "name": name, "content": content, "is_error": is_error, "images": images}

    async def _blender_to_unity(self, args: Dict[str, Any]) -> Dict[str, Any]:
        name = re.sub(r'[<>:"/\\|?*]+', "_", str(args.get("name") or "FromBlender")).strip() or "FromBlender"
        folder = str(args.get("folder") or "Models/FromBlender").replace("\\", "/").strip("/")
        if folder.lower().startswith("assets/"):
            folder = folder[7:]
        if ".." in folder.split("/"):
            raise ValueError("folder must stay inside Assets")
        project = (await self.unity.call("Unity_GetProjectVersion", {})).get("projectPath")
        if not project:
            raise ValueError("Unity didn't report its project folder")
        asset = f"Assets/{folder}/{name}.fbx" if folder else f"Assets/{name}.fbx"
        export = {"filepath": os.path.join(project, *asset.split("/")), "format": "fbx"}
        if args.get("objects"):
            export["objects"] = args["objects"]
        exported = await self.blender.call("blender_export_asset", export)
        await self.unity.call("Unity_RefreshAssets", {})
        result = {"success": True, "asset": asset, "message": f"{exported.get('message', 'Exported')}; imported as {asset}"}
        if args.get("place", True):
            create = {"asset": asset, "name": name}
            if args.get("position") is not None:
                create["position"] = args["position"]
            placed = await self.unity.call("Unity_CreateGameObject", create)
            result["message"] += f"; placed '{placed.get('name', name)}' in the scene"
            result["path"] = placed.get("path")
        return result

    def _project_path(self) -> str:
        return (self.unity.info or {}).get("projectPath") or ""

    def _check_overwrite(self, path: str):
        """Replacing a script the model hasn't fully read would throw away the user's code; keep a copy when it has."""
        try:
            file = scripts.resolve(self._project_path(), path)
        except ValueError:
            return  # not an existing script: the bridge validates the path
        if file not in self._scripts_read:
            raise ValueError(f"{path} already exists. Read it with eye_read_script, then change it with eye_edit_script.")
        scripts.back_up(file)

    async def _dispatch(self, spec: Dict[str, Any], args: Dict[str, Any]) -> Any:
        name = spec["name"]
        if spec["engine"] == "unity":
            if name == "Unity_CaptureActiveView":
                args.setdefault("maxSize", 768)
            if name == "Unity_CreateScript" and args.get("overwrite"):
                self._check_overwrite(args.get("path"))
            return await self.unity.call(name, args)
        if spec["engine"] == "blender":
            if name == "blender_render_viewport":
                args.setdefault("max_size", 768)
            return await self.blender.call(name, args)
        if name == "eye_update_plan":
            self.steps = [{"id": i + 1, "task": str(s.get("title", "")), "status": str(s.get("status", "pending")).upper()}
                          for i, s in enumerate(args.get("steps", []))]
            self._notify("PLAN_UPDATED", {"steps": self.steps})
            artifact_generator.write_checklist(self.current_goal, self.steps)
            return {"success": True, "message": "Checklist shown to the user."}
        if name == "eye_blender_to_unity":
            return await self._blender_to_unity(args)
        if name == "eye_read_script":
            file = scripts.resolve(self._project_path(), args.get("path"))
            result = scripts.read(file, args.get("start_line") or 1)
            if (args.get("start_line") or 1) <= 1 and "next_start_line" not in result:
                self._scripts_read.add(file)
            return result
        if name == "eye_edit_script":
            file = scripts.resolve(self._project_path(), args.get("path"))
            backup = scripts.edit(file, args.get("old_text") or "", args.get("new_text") or "")
            await self.unity.call("Unity_RefreshAssets", {})
            return {"success": True, "message": f"Edited {args['path']} (previous version saved to {backup}). Unity is compiling; "
                                                "check Unity_ReadConsoleLogs with errorsOnly."}
        if name == "eye_list_windows":
            wins = await asyncio.to_thread(capture_engine.get_open_windows)
            return {"windows": [{"title": w["title"], "app": w["process"], "minimized": w["minimized"]} for w in wins]}
        if name == "eye_look_at_window":
            win = await asyncio.to_thread(capture_engine.find_window, args.get("title", ""))
            if not win:
                raise ValueError(f"No open window matches '{args.get('title')}'. Call eye_list_windows.")
            try:
                frame = await asyncio.to_thread(capture_engine.capture_frame, win["hwnd"], None, 1280, 80)
            except CaptureError as e:
                raise ValueError(str(e))
            return {"success": True, "window": win["title"], "width": frame["width"], "height": frame["height"],
                    "_image": {"mime": "image/jpeg", "data": frame["base64"]}}
        raise ValueError(f"No handler for {name}")
