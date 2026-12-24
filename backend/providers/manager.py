"""AI provider adapters with native tool calling.

The agent keeps one provider-neutral transcript:
  {"role": "user", "text": str, "images": [{"mime": str, "data": base64}]}
  {"role": "assistant", "text": str, "tool_calls": [{"id", "name", "args"}], "raw": <provider-native turn>, "provider": id}
  {"role": "tool", "results": [{"id", "name", "content": str, "is_error": bool, "images": [...]}]}
Each adapter converts it to its own wire format and returns
  {"text", "tool_calls", "raw", "stop", "model"}.
"raw" lets an adapter replay its own turns exactly (Claude thinking blocks, Gemini thought signatures)."""
import json
import logging
import re
import time
import uuid
from typing import Any, Dict, List, Optional

import httpx

from ..config import settings_manager

logger = logging.getLogger("provider_manager")

MAX_TOKENS = 16000
# Models that accept server-side refusal fallbacks (`fallbacks="default"`).
CLAUDE_FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1"}
CLAUDE_FALLBACK_BETA = "server-side-fallback-2026-07-01"

FALLBACK_ROSTERS = {
    "anthropic": ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"],
    "gemini": ["gemini-2.5-pro", "gemini-2.5-flash"],
    "openai": ["gpt-4o", "gpt-4o-mini"],
    "openrouter": ["openrouter/auto"],
    "nvidia_nim": ["meta/llama-3.3-70b-instruct"],
    "offline": ["keyword-planner"],
}
# Listing endpoints return embeddings, speech, image models etc.; these can't drive the agent.
_NOT_CHAT = ("embed", "tts", "whisper", "dall-e", "image", "audio", "moderation", "transcribe", "realtime", "aqa", "imagen", "veo")


class ProviderError(RuntimeError):
    pass


def _error_text(resp: httpx.Response) -> str:
    """The human part of an API error body: OpenAI, Gemini and Anthropic all nest it under error.message."""
    try:
        data = resp.json()
        err = data.get("error", data) if isinstance(data, dict) else data
        msg = err.get("message") if isinstance(err, dict) else err
        if msg:
            return _short(msg)
    except ValueError:
        pass
    return _short(resp.text)


def _short(text: str, n: int = 300) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n] + "…"


# ------------------------------------------------------------------ Anthropic (official SDK)

def _claude_echoable(blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """After a mid-output refusal fallback, model-internal blocks before the last `fallback` block must not be echoed."""
    last = max((i for i, b in enumerate(blocks) if b.get("type") == "fallback"), default=-1)
    if last < 0:
        return blocks
    keep_before = {"text", "fallback"}
    return [b for i, b in enumerate(blocks) if i >= last or b.get("type") in keep_before]


async def _anthropic_complete(p: Dict[str, Any], system: str, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]):
    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=p["api_key"], base_url=p.get("base_url") or None, max_retries=3)
    wire = []
    for m in messages:
        if m["role"] == "user":
            content = [{"type": "text", "text": m["text"]}] + [
                {"type": "image", "source": {"type": "base64", "media_type": i["mime"], "data": i["data"]}} for i in m.get("images", [])]
            wire.append({"role": "user", "content": content})
        elif m["role"] == "assistant":
            if m.get("provider") == "anthropic" and m.get("raw"):
                wire.append({"role": "assistant", "content": m["raw"]})
            else:
                content = ([{"type": "text", "text": m["text"]}] if m.get("text") else []) + [
                    {"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["args"]} for c in m.get("tool_calls", [])]
                wire.append({"role": "assistant", "content": content or [{"type": "text", "text": "(no output)"}]})
        else:  # all results of one turn go back in a single user message
            content = []
            for r in m["results"]:
                inner = [{"type": "text", "text": r["content"]}] + [
                    {"type": "image", "source": {"type": "base64", "media_type": i["mime"], "data": i["data"]}} for i in r.get("images", [])]
                content.append({"type": "tool_result", "tool_use_id": r["id"], "content": inner, "is_error": r["is_error"]})
            wire.append({"role": "user", "content": content})

    kwargs = dict(model=p["model"], max_tokens=MAX_TOKENS, system=system, messages=wire,
                  tools=[{"name": t["name"], "description": t["description"], "input_schema": t["input_schema"]} for t in tools],
                  cache_control={"type": "ephemeral"})  # the transcript grows each turn; cache the shared prefix
    if p["model"] in CLAUDE_FALLBACK_MODELS:
        stream_ctx = client.beta.messages.stream(betas=[CLAUDE_FALLBACK_BETA], fallbacks="default", **kwargs)
    else:
        stream_ctx = client.messages.stream(**kwargs)
    async with stream_ctx as stream:
        msg = await stream.get_final_message()

    if msg.stop_reason == "refusal":
        details = getattr(msg, "stop_details", None)
        raise ProviderError(f"Claude declined this request{': ' + details.explanation if details and getattr(details, 'explanation', None) else ''}")
    raw = _claude_echoable([b.model_dump(mode="json", exclude_none=True, by_alias=True) for b in msg.content])
    text = "\n".join(b["text"] for b in raw if b.get("type") == "text").strip()
    calls = [{"id": b["id"], "name": b["name"], "args": b.get("input") or {}} for b in raw if b.get("type") == "tool_use"]
    return {"text": text, "tool_calls": calls, "raw": raw, "stop": msg.stop_reason, "model": msg.model}


# ------------------------------------------------------------------ OpenAI-compatible (OpenAI, OpenRouter, NIM, Ollama, LM Studio)

def _oa_headers(p: Dict[str, Any]) -> Dict[str, str]:
    h = {"Content-Type": "application/json"}
    if p.get("api_key"):
        h["Authorization"] = f"Bearer {p['api_key']}"
    return h


async def _ollama_complete(p: Dict[str, Any], system: str, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]):
    """Ollama's own API. Its OpenAI-style one can't set the context size, and the usual default (4096 tokens) is smaller
    than our tool list: Ollama then silently drops the start of the conversation, including the user's goal."""
    wire: List[Dict[str, Any]] = [{"role": "system", "content": system}]
    images = 0
    for m in messages:
        if m["role"] == "user":
            wire.append({"role": "user", "content": m["text"], "images": [i["data"] for i in m.get("images", [])]})
        elif m["role"] == "assistant":
            wire.append({"role": "assistant", "content": m.get("text") or "",
                         "tool_calls": [{"function": {"name": c["name"], "arguments": c["args"]}} for c in m.get("tool_calls") or []]})
        else:
            for r in m["results"]:
                wire.append({"role": "tool", "tool_name": r["name"], "content": ("ERROR: " if r["is_error"] else "") + r["content"]})
            shots = [i["data"] for r in m["results"] for i in r.get("images", [])]
            if shots:
                wire.append({"role": "user", "content": "Screenshots returned by the tools above:", "images": shots})
        images += len(wire[-1].get("images", []))
    wire_tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                    "parameters": t["input_schema"]}} for t in tools]
    # About 3 characters per token, 2000 tokens per image, and room for the answer.
    need = (sum(len(w["content"]) + len(json.dumps(w.get("tool_calls", ""))) for w in wire) + len(json.dumps(wire_tools))) // 3 \
        + 2000 * images + 4096
    # shortcut: at most 32k, as more rarely fits a home GPU; raise it if long local runs start forgetting the goal.
    body = {"model": p["model"], "messages": wire, "tools": wire_tools, "stream": False,
            "options": {"num_ctx": 16384 if need <= 16384 else 32768}}
    base = p["base_url"].rstrip("/").removesuffix("/v1")
    async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=10)) as client:
        try:
            resp = await client.post(base + "/api/chat", headers=_oa_headers(p), json=body)
        except httpx.ConnectError as e:
            raise ProviderError(f"Can't reach {base}. Is Ollama running?") from e
    if resp.status_code != 200:
        hint = " (pick a model that supports tools)" if "support tools" in resp.text.lower() else ""
        raise ProviderError(f"{p.get('name')}: {_error_text(resp)} (HTTP {resp.status_code}){hint}")
    data = resp.json()
    msg = data.get("message") or {}
    calls = [{"id": f"call_{uuid.uuid4().hex[:8]}", "name": c["function"].get("name"), "args": c["function"].get("arguments") or {}}
             for c in msg.get("tool_calls") or []]
    return {"text": (msg.get("content") or "").strip(), "tool_calls": calls, "raw": None,
            "stop": data.get("done_reason"), "model": data.get("model", p["model"])}


async def _openai_complete(p: Dict[str, Any], system: str, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]):
    if not p.get("base_url"):
        raise ProviderError(f"{p.get('name', 'This provider')} has no base URL. Set it in Settings.")
    if not p.get("model"):
        raise ProviderError(f"Pick a model for {p.get('name', 'this provider')} in Settings.")
    if p.get("id") == "ollama":
        return await _ollama_complete(p, system, messages, tools)

    def img_part(i):
        return {"type": "image_url", "image_url": {"url": f"data:{i['mime']};base64,{i['data']}"}}

    wire = [{"role": "system", "content": system}]
    for m in messages:
        if m["role"] == "user":
            wire.append({"role": "user", "content": [{"type": "text", "text": m["text"]}] + [img_part(i) for i in m.get("images", [])]
                         if m.get("images") else m["text"]})
        elif m["role"] == "assistant":
            msg = {"role": "assistant", "content": m.get("text") or None}
            if m.get("tool_calls"):
                msg["tool_calls"] = [{"id": c["id"], "type": "function",
                                      "function": {"name": c["name"], "arguments": json.dumps(c["args"])}} for c in m["tool_calls"]]
            wire.append(msg)
        else:
            images = []
            for r in m["results"]:
                wire.append({"role": "tool", "tool_call_id": r["id"],
                             "content": ("ERROR: " if r["is_error"] else "") + r["content"]})
                images += r.get("images", [])
            if images:  # tool messages can't carry images in this API
                wire.append({"role": "user", "content": [{"type": "text", "text": "Screenshots returned by the tools above:"}]
                             + [img_part(i) for i in images]})

    body = {"model": p["model"], "messages": wire}
    if tools:
        body["tools"] = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                           "parameters": t["input_schema"]}} for t in tools]
        body["tool_choice"] = "auto"
    async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=10)) as client:
        try:
            resp = await client.post(p["base_url"].rstrip("/") + "/chat/completions", headers=_oa_headers(p), json=body)
        except httpx.ConnectError as e:
            raise ProviderError(f"Can't reach {p['base_url']}. Is {p.get('name', 'the server')} running?") from e
    if resp.status_code != 200:
        hint = " (this model may not support tool calling; pick another)" if "tool" in resp.text.lower() else ""
        raise ProviderError(f"{p.get('name')}: {_error_text(resp)} (HTTP {resp.status_code}){hint}")
    data = resp.json()
    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    calls = []
    for c in msg.get("tool_calls") or []:
        fn = c.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except ValueError:
            args = {"__invalid_json__": fn.get("arguments")}
        calls.append({"id": c.get("id") or f"call_{uuid.uuid4().hex[:8]}", "name": fn.get("name"), "args": args})
    return {"text": (msg.get("content") or "").strip(), "tool_calls": calls, "raw": None,
            "stop": choice.get("finish_reason"), "model": data.get("model", p["model"])}


# ------------------------------------------------------------------ Google Gemini

def _gemini_schema(schema: Dict[str, Any]) -> Dict[str, Any]:
    """Gemini rejects objects without properties; free-form objects become JSON strings (decoded before dispatch)."""
    if schema.get("type") == "object" and not schema.get("properties"):
        return {"type": "string", "description": (schema.get("description", "") + " (a JSON object)").strip()}
    out = {k: v for k, v in schema.items() if k not in ("properties", "items")}
    if "properties" in schema:
        out["properties"] = {k: _gemini_schema(v) for k, v in schema["properties"].items()}
        if not out.get("required"):
            out.pop("required", None)
    if "items" in schema:
        out["items"] = _gemini_schema(schema["items"])
    return out


async def _gemini_complete(p: Dict[str, Any], system: str, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]):
    def img(i):
        return {"inlineData": {"mimeType": i["mime"], "data": i["data"]}}

    contents = []
    for m in messages:
        if m["role"] == "user":
            contents.append({"role": "user", "parts": [{"text": m["text"]}] + [img(i) for i in m.get("images", [])]})
        elif m["role"] == "assistant":
            if m.get("provider") == "gemini" and m.get("raw"):
                contents.append({"role": "model", "parts": m["raw"]})  # keeps thought signatures
            else:
                parts = ([{"text": m["text"]}] if m.get("text") else []) + [
                    {"functionCall": {"name": c["name"], "args": c["args"]}} for c in m.get("tool_calls", [])]
                contents.append({"role": "model", "parts": parts or [{"text": "(no output)"}]})
        else:
            parts = []
            for r in m["results"]:
                try:
                    payload = json.loads(r["content"])
                except ValueError:
                    payload = r["content"]
                key = "error" if r["is_error"] else "result"
                parts.append({"functionResponse": {"name": r["name"], "response": {key: payload}}})
                parts += [img(i) for i in r.get("images", [])]
            contents.append({"role": "user", "parts": parts})

    decls = []
    for t in tools:
        d = {"name": t["name"], "description": t["description"]}
        if t["input_schema"].get("properties"):
            d["parameters"] = _gemini_schema(t["input_schema"])
        decls.append(d)
    body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents}
    if decls:
        body["tools"] = [{"functionDeclarations": decls}]
    url = f"{p['base_url'].rstrip('/')}/models/{p['model']}:generateContent"
    async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=10)) as client:
        resp = await client.post(url, headers={"x-goog-api-key": p["api_key"]}, json=body)
    if resp.status_code != 200:
        raise ProviderError(f"Gemini: {_error_text(resp)} (HTTP {resp.status_code})")
    data = resp.json()
    cand = (data.get("candidates") or [{}])[0]
    parts = (cand.get("content") or {}).get("parts") or []
    if not parts and cand.get("finishReason") not in (None, "STOP"):
        raise ProviderError(f"Gemini stopped without answering ({cand.get('finishReason')})")
    text = "\n".join(x["text"] for x in parts if "text" in x and not x.get("thought")).strip()
    calls = [{"id": f"g{i}_{uuid.uuid4().hex[:6]}", "name": x["functionCall"]["name"], "args": x["functionCall"].get("args") or {}}
             for i, x in enumerate(parts) if "functionCall" in x]
    return {"text": text, "tool_calls": calls, "raw": parts, "stop": cand.get("finishReason"), "model": p["model"]}


# ------------------------------------------------------------------ Offline keyword planner (no AI)

def _offline_plan(goal: str, tool_names: List[str]) -> List[Dict[str, Any]]:
    """A fixed recipe from keywords, for trying the app without an AI provider."""
    low = goal.lower()
    has = set(tool_names)
    calls: List[Dict[str, Any]] = []

    def add(tool, **args):
        if tool in has:
            calls.append({"id": f"off_{len(calls)}", "name": tool, "args": args})

    physics = any(w in low for w in ("physic", "rigid", "gravity", "fall"))
    if any(w in low for w in ("blender", "mesh", "monkey", "suzanne", "model")) and "blender_create_primitive" in has:
        kind = "monkey" if ("monkey" in low or "suzanne" in low) else "cube" if "cube" in low else "sphere"
        add("blender_create_primitive", primitive_type=kind, name=f"Eye_{kind.title()}")
        add("blender_modify_mesh", name=f"Eye_{kind.title()}", action="smooth")
        add("blender_set_material", name=f"Eye_{kind.title()}", color=[0.1, 0.6, 1.0], metallic=0.6, roughness=0.3)
        add("blender_render_viewport")
        return calls
    if "Unity_GetHierarchy" not in has:
        return calls
    add("Unity_GetHierarchy", maxDepth=2, includeComponents=False)
    if any(w in low for w in ("floor", "ground", "terrain", "plane", "platform")):
        add("Unity_CreateGameObject", name="Ground", primitiveType="Plane", scale=[3, 1, 3], color=[0.3, 0.5, 0.3])
    for shape in ("sphere", "cube", "capsule", "cylinder"):
        if shape in low or (shape == "cube" and "box" in low):
            name = shape.title()
            add("Unity_CreateGameObject", name=name, primitiveType=name, position=[0, 2, 0])
            if physics:
                add("Unity_ModifyComponent", target=name, componentType="Rigidbody", properties={"useGravity": True})
    if any(w in low for w in ("light", "lamp", "sun")):
        add("Unity_CreateGameObject", name="Key Light", primitiveType="Empty", position=[0, 4, 0])
        add("Unity_ModifyComponent", target="Key Light", componentType="Light", properties={"intensity": 2, "type": "Point"})
    if any(w in low for w in ("button", "menu", "ui", "hud", "text")):
        label = "START" if "start" in low else "PLAY" if "play" in low else "Hello"
        add("Unity_AddUIElement", elementType="Button" if ("button" in low or "menu" in low) else "Text", name=f"{label} UI", text=label)
    if len(calls) == 1:
        add("Unity_CreateGameObject", name="New Object", primitiveType="Cube", position=[0, 1, 0])
    add("Unity_ReadConsoleLogs", errorsOnly=True, limit=10)
    add("Unity_CaptureActiveView", view="scene", maxSize=640)
    return calls


async def _offline_complete(p, system, messages, tools):
    if not any(m["role"] == "assistant" for m in messages):
        goal = next((m["text"] for m in reversed(messages) if m["role"] == "user"), "")
        goal = goal.split("Goal:", 1)[-1].strip()
        calls = _offline_plan(goal, [t["name"] for t in tools])
        if not calls:
            return {"text": "The offline planner needs Unity or Blender connected and only understands simple requests "
                            "(cube, sphere, ground, light, button, monkey). Add an AI provider in Settings for anything else.",
                    "tool_calls": [], "raw": None, "stop": "end_turn", "model": "keyword-planner"}
        return {"text": f"Offline planner: {len(calls)} steps from keywords.", "tool_calls": calls, "raw": None,
                "stop": "tool_use", "model": "keyword-planner"}
    failures = sum(1 for m in messages if m["role"] == "tool" for r in m["results"] if r["is_error"])
    text = "Done." if not failures else f"Finished with {failures} failed step(s); see the log."
    return {"text": text + " (Offline planner: connect an AI provider for real reasoning.)", "tool_calls": [], "raw": None,
            "stop": "end_turn", "model": "keyword-planner"}


ADAPTERS = {"anthropic": _anthropic_complete, "openai_compatible": _openai_complete,
            "gemini": _gemini_complete, "offline": _offline_complete}


_IMAGE_REFUSAL = re.compile(r"image|multimodal|vision", re.I)
_IMAGE_NOTE = "[An image was attached here, but this model can't read images.]"


def _has_images(messages: List[Dict[str, Any]]) -> bool:
    return any(m.get("images") or any(r.get("images") for r in m.get("results", [])) for m in messages)


def _without_images(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for m in messages:
        if m.get("images"):
            m = {**m, "images": [], "text": f"{m.get('text', '')}\n{_IMAGE_NOTE}"}
        if any(r.get("images") for r in m.get("results", [])):
            m = {**m, "results": [{**r, "images": [], "content": f"{r.get('content', '')}\n{_IMAGE_NOTE}"}
                                  if r.get("images") else r for r in m["results"]]}
        out.append(m)
    return out


class ProviderManager:
    def __init__(self):
        self._text_only: set = set()  # (provider, model) pairs that refused images this session

    def active(self) -> Dict[str, Any]:
        return settings_manager.active_provider()

    async def complete(self, system: str, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]],
                       provider: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        p = provider or self.active()
        if p.get("needs_key") and not p.get("api_key"):
            raise ProviderError(f"{p.get('name')} needs an API key. Add it in Settings (or pick the Offline planner).")
        adapter = ADAPTERS.get(p.get("type"))
        if adapter is None:
            raise ProviderError(f"Unknown provider type '{p.get('type')}'")
        key = (p.get("id") or p.get("name"), p.get("model"))
        if key in self._text_only:
            messages = _without_images(messages)
        try:
            return await adapter(p, system, messages, tools)
        except ProviderError as e:
            # Text-only models (e.g. many local ones) reject screenshots; carry on without them.
            if key in self._text_only or not _has_images(messages) or not _IMAGE_REFUSAL.search(str(e)):
                raise
            logger.info("%s can't read images; continuing without them", key)
            self._text_only.add(key)
            return await adapter(p, system, _without_images(messages), tools)

    async def list_models(self, provider_id: str) -> List[Dict[str, str]]:
        """Models the provider offers, live when possible; a short built-in list otherwise."""
        p = settings_manager.settings["providers"].get(provider_id, {})
        try:
            ids = await self._fetch_model_ids(p)
        except Exception as e:
            logger.info("Model listing failed for %s: %s", provider_id, e)
            ids = []
        ids = [i for i in ids if not any(x in i.lower() for x in _NOT_CHAT)] or FALLBACK_ROSTERS.get(provider_id, [])
        if p.get("model") and p["model"] not in ids:
            ids = [p["model"]] + ids
        return [{"id": i, "name": i} for i in ids]

    async def _fetch_model_ids(self, p: Dict[str, Any]) -> List[str]:
        kind = p.get("type")
        if kind == "offline" or (p.get("needs_key") and not p.get("api_key")):
            return []
        async with httpx.AsyncClient(timeout=8) as client:
            if kind == "anthropic":
                resp = await client.get(p["base_url"].rstrip("/") + "/v1/models?limit=100",
                                        headers={"x-api-key": p["api_key"], "anthropic-version": "2023-06-01"})
                resp.raise_for_status()
                return [m["id"] for m in resp.json().get("data", [])]
            if kind == "gemini":
                resp = await client.get(p["base_url"].rstrip("/") + "/models?pageSize=200", headers={"x-goog-api-key": p["api_key"]})
                resp.raise_for_status()
                return [m["name"].replace("models/", "") for m in resp.json().get("models", [])
                        if "generateContent" in m.get("supportedGenerationMethods", [])]
            resp = await client.get(p["base_url"].rstrip("/") + "/models", headers=_oa_headers(p))
            resp.raise_for_status()
            data = resp.json()
            return sorted(m["id"] for m in (data if isinstance(data, list) else data.get("data") or []))  # Together sends a bare list

    async def test_connection(self, provider_id: str) -> Dict[str, Any]:
        """Checks the endpoint by listing models (free), then the key and the chosen model with one tiny request."""
        p = settings_manager.settings["providers"].get(provider_id)
        if p is None:
            return {"success": False, "message": f"Unknown provider '{provider_id}'"}
        if p.get("type") == "offline":
            return {"success": True, "latency_ms": 0, "message": "The offline planner is built in; no connection needed."}
        if p.get("needs_key") and not p.get("api_key"):
            return {"success": False, "message": f"Add your {p.get('name')} API key first."}
        start = time.perf_counter()
        try:
            await self._fetch_model_ids(p)
        except httpx.HTTPStatusError as e:
            code = e.response.status_code
            if code != 404 or not p.get("model"):  # some servers have no model list; the request below decides
                reason = "the API key was rejected" if code in (401, 403) else f"HTTP {code}"
                hint = " Type a model name if this server has no model list." if code == 404 else ""
                return {"success": False, "message": f"{p.get('name')}: {reason}. {_error_text(e.response)}{hint}"}
        except httpx.HTTPError as e:
            return {"success": False, "message": f"Can't reach {p.get('base_url')}: {type(e).__name__}. "
                                                 + ("Is it running?" if p.get("is_local") else "Check your connection.")}
        except (httpx.InvalidURL, ValueError):
            return {"success": False, "message": f"{p.get('base_url') or 'An empty address'} isn't an OpenAI-compatible API. "
                                                 "The address usually ends in /v1."}
        latency = round((time.perf_counter() - start) * 1000)
        model = p.get("model")
        if not model:
            return {"success": False, "latency_ms": latency, "message": "Connected. Now pick a model."}
        # Some services list models without checking the key, and billing or model access can still fail.
        start = time.perf_counter()
        try:
            await self.complete("Reply with the single word OK.", [{"role": "user", "text": "ping", "images": []}], [],
                                {"id": provider_id, **p})
        except Exception as e:
            return {"success": False, "latency_ms": latency, "message": f"Connected, but {model} couldn't answer: {_short(str(e), 220)}"}
        latency = round((time.perf_counter() - start) * 1000)
        return {"success": True, "latency_ms": latency, "model": model, "message": f"{p.get('name')} · {model} answered in {latency} ms"}


provider_manager = ProviderManager()
