"""Each adapter's wire format, checked against captured requests (no network)."""
import asyncio
import json

import httpx
import pytest

from backend.agent.tools import BY_NAME, TOOLS
from backend.providers import manager as pm

TRANSCRIPT = [
    {"role": "user", "text": "Goal: add a cube", "images": [{"mime": "image/png", "data": "UE5H"}]},
    {"role": "assistant", "text": "Adding it.", "tool_calls": [{"id": "t1", "name": "Unity_CreateGameObject", "args": {"name": "Box"}}],
     "raw": None, "provider": "other"},
    {"role": "tool", "results": [{"id": "t1", "name": "Unity_CreateGameObject", "content": '{"success": true}', "is_error": False,
                                  "images": [{"mime": "image/jpeg", "data": "SlBH"}]}]},
]
TOOLS_SUBSET = [BY_NAME["Unity_CreateGameObject"], BY_NAME["Unity_ModifyComponent"], BY_NAME["Unity_GetProjectVersion"]]


class _Capture:
    def __init__(self, reply):
        self.reply, self.body, self.url, self.headers = reply, None, None, None

    def install(self, monkeypatch):
        cap = self

        async def post(self_client, url, headers=None, json=None, **kw):
            cap.url, cap.headers, cap.body = url, headers, json
            return httpx.Response(200, json=cap.reply, request=httpx.Request("POST", url))
        monkeypatch.setattr(httpx.AsyncClient, "post", post)
        return self


def test_openai_compatible_format(monkeypatch):
    cap = _Capture({"model": "m", "choices": [{"finish_reason": "tool_calls", "message": {"content": None, "tool_calls": [
        {"id": "x1", "function": {"name": "Unity_GetProjectVersion", "arguments": "{}"}},
        {"id": "x2", "function": {"name": "Unity_CreateGameObject", "arguments": "{not json"}}]}}]}).install(monkeypatch)
    p = {"name": "Test", "type": "openai_compatible", "base_url": "http://x/v1/", "model": "m", "api_key": "k"}
    out = asyncio.run(pm._openai_complete(p, "SYS", TRANSCRIPT, TOOLS_SUBSET))

    assert cap.url == "http://x/v1/chat/completions" and cap.headers["Authorization"] == "Bearer k"
    msgs = cap.body["messages"]
    assert msgs[0] == {"role": "system", "content": "SYS"}
    assert msgs[1]["content"][1]["image_url"]["url"] == "data:image/png;base64,UE5H"
    assert msgs[2]["tool_calls"][0]["function"] == {"name": "Unity_CreateGameObject", "arguments": '{"name": "Box"}'}
    assert msgs[3] == {"role": "tool", "tool_call_id": "t1", "content": '{"success": true}'}
    assert msgs[4]["role"] == "user" and msgs[4]["content"][1]["image_url"]["url"].endswith("SlBH")  # tool image follows
    assert cap.body["tools"][0]["function"]["parameters"] == BY_NAME["Unity_CreateGameObject"]["input_schema"]
    assert out["tool_calls"][0] == {"id": "x1", "name": "Unity_GetProjectVersion", "args": {}}
    assert "__invalid_json__" in out["tool_calls"][1]["args"]


def test_gemini_format_and_schema(monkeypatch):
    parts = [{"text": "thinking", "thought": True}, {"text": "On it."},
             {"functionCall": {"name": "Unity_ModifyComponent", "args": {"target": "Box"}}, "thoughtSignature": "sig"}]
    cap = _Capture({"candidates": [{"finishReason": "STOP", "content": {"role": "model", "parts": parts}}]}).install(monkeypatch)
    p = {"type": "gemini", "base_url": "https://g/v1beta", "model": "gm", "api_key": "gk"}
    out = asyncio.run(pm._gemini_complete(p, "SYS", TRANSCRIPT, TOOLS_SUBSET))

    assert cap.url == "https://g/v1beta/models/gm:generateContent"
    assert cap.headers == {"x-goog-api-key": "gk"} and "gk" not in cap.url  # key stays out of URLs and logs
    body = cap.body
    assert body["systemInstruction"]["parts"][0]["text"] == "SYS"
    fr = body["contents"][2]["parts"][0]["functionResponse"]
    assert fr == {"name": "Unity_CreateGameObject", "response": {"result": {"success": True}}}
    decls = {d["name"]: d for d in body["tools"][0]["functionDeclarations"]}
    assert "parameters" not in decls["Unity_GetProjectVersion"]  # no empty objects
    assert decls["Unity_ModifyComponent"]["parameters"]["properties"]["properties"]["type"] == "string"
    assert out["text"] == "On it." and out["tool_calls"][0]["name"] == "Unity_ModifyComponent"
    assert out["raw"] == parts  # replayed verbatim next turn, keeping the thought signature


def test_gemini_replays_its_own_turns_verbatim(monkeypatch):
    cap = _Capture({"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "ok"}]}}]}).install(monkeypatch)
    raw = [{"functionCall": {"name": "a", "args": {}}, "thoughtSignature": "sig"}]
    msgs = [TRANSCRIPT[0], {"role": "assistant", "text": "", "tool_calls": [], "raw": raw, "provider": "gemini"}]
    asyncio.run(pm._gemini_complete({"base_url": "https://g", "model": "m", "api_key": "k"}, "S", msgs, []))
    assert cap.body["contents"][1] == {"role": "model", "parts": raw}


def test_every_tool_schema_converts_for_gemini():
    for t in TOOLS:
        json.dumps(pm._gemini_schema(t["input_schema"]))  # must not raise


def test_anthropic_request(monkeypatch):
    captured = {}

    class Block:
        def __init__(self, d):
            self.d = d

        def model_dump(self, **kw):
            return self.d

    class Msg:
        stop_reason, model = "tool_use", "claude-opus-5-5"
        content = [Block({"type": "thinking", "thinking": "", "signature": "s"}), Block({"type": "text", "text": "Hi"}),
                   Block({"type": "tool_use", "id": "tu1", "name": "Unity_GetProjectVersion", "input": {}})]

    class Stream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            pass

        async def get_final_message(self):
            return Msg()

    class Messages:
        def stream(self, **kw):
            captured.update(kw)
            return Stream()

    class FakeClient:
        def __init__(self, **kw):
            captured["client"] = kw
            self.messages = Messages()
            self.beta = type("B", (), {"messages": Messages()})()

    import anthropic
    monkeypatch.setattr(anthropic, "AsyncAnthropic", FakeClient)
    p = {"type": "anthropic", "model": "claude-opus-5-5", "api_key": "ak", "base_url": "https://api.anthropic.com"}
    out = asyncio.run(pm._anthropic_complete(p, "SYS", TRANSCRIPT, TOOLS_SUBSET))

    assert captured["betas"] == [pm.CLAUDE_FALLBACK_BETA] and captured["fallbacks"] == "default"
    assert "temperature" not in captured and captured["system"] == "SYS"
    wire = captured["messages"]
    assert wire[0]["content"][1]["source"] == {"type": "base64", "media_type": "image/png", "data": "UE5H"}
    tr = wire[2]["content"][0]
    assert tr["type"] == "tool_result" and tr["tool_use_id"] == "t1" and tr["is_error"] is False
    assert tr["content"][1]["source"]["data"] == "SlBH"
    assert out["raw"][0]["type"] == "thinking"  # echoed back unchanged next turn
    assert out["tool_calls"] == [{"id": "tu1", "name": "Unity_GetProjectVersion", "args": {}}] and out["text"] == "Hi"


def test_anthropic_older_models_skip_fallbacks(monkeypatch):
    captured = {}

    class Msg:
        stop_reason, model, content = "end_turn", "claude-haiku-5-5", []

    class S:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def get_final_message(self): return Msg()

    class M:
        def stream(self, **kw):
            captured.update(kw)
            return S()

    class C:
        def __init__(self, **kw):
            self.messages = M()
            self.beta = None

    import anthropic
    monkeypatch.setattr(anthropic, "AsyncAnthropic", C)
    asyncio.run(pm._anthropic_complete({"model": "claude-haiku-5-5", "api_key": "k"}, "S", TRANSCRIPT[:1], []))
    assert "fallbacks" not in captured


def test_fallback_echo_drops_internal_blocks_before_the_switch():
    blocks = [{"type": "thinking"}, {"type": "text", "text": "a"}, {"type": "tool_use"}, {"type": "fallback"},
              {"type": "thinking"}, {"type": "tool_use", "id": "z"}]
    assert pm._claude_echoable(blocks) == [{"type": "text", "text": "a"}, {"type": "fallback"},
                                           {"type": "thinking"}, {"type": "tool_use", "id": "z"}]


def test_offline_planner_only_uses_available_tools():
    unity_tools = [t["name"] for t in TOOLS if t["engine"] == "unity"]
    calls = pm._offline_plan("a sphere with physics and a start button", unity_tools)
    names = [c["name"] for c in calls]
    assert "Unity_CreateGameObject" in names and "Unity_AddUIElement" in names
    assert any(c["args"].get("componentType") == "Rigidbody" for c in calls)
    assert pm._offline_plan("make a cube", []) == []


def test_missing_key_is_a_clear_error():
    with pytest.raises(pm.ProviderError, match="needs an API key"):
        asyncio.run(pm.provider_manager.complete("s", [], [], {"name": "X", "type": "anthropic", "needs_key": True, "api_key": ""}))


def test_text_only_model_retries_without_images(monkeypatch):
    import asyncio
    from backend.providers import manager as m
    calls = []

    async def fake(p, system, messages, tools):
        calls.append(messages)
        if m._has_images(messages):
            raise m.ProviderError("Ollama (local): model does not support multimodal requests (HTTP 400)")
        return {"text": "ok", "tool_calls": []}
    monkeypatch.setitem(m.ADAPTERS, "openai_compatible", fake)
    pm = m.ProviderManager()
    p = {"id": "ollama", "type": "openai_compatible", "model": "qwen3:14b", "needs_key": False}
    msgs = [{"role": "user", "text": "hi", "images": [{"mime": "image/png", "data": "AA=="}]},
            {"role": "tool", "results": [{"id": "1", "name": "t", "content": "shot", "images": [{"mime": "image/png", "data": "AA=="}]}]}]
    assert asyncio.run(pm.complete("s", msgs, [], p))["text"] == "ok"
    assert len(calls) == 2 and not m._has_images(calls[1])
    assert "can't read images" in calls[1][0]["text"] and "can't read images" in calls[1][1]["results"][0]["content"]
    asyncio.run(pm.complete("s", msgs, [], p))  # remembered: no failing first attempt
    assert len(calls) == 3

    async def other_error(p, system, messages, tools):
        raise m.ProviderError("rate limited (HTTP 429)")
    monkeypatch.setitem(m.ADAPTERS, "openai_compatible", other_error)
    with pytest.raises(m.ProviderError):
        asyncio.run(m.ProviderManager().complete("s", msgs, [], p))


def _serve(monkeypatch, models, chat=None, models_status=200):
    """Fake one OpenAI-compatible server: its /models reply and its /chat/completions reply."""
    async def get(self_client, url, headers=None, **kw):
        kind = {"text": models} if isinstance(models, str) else {"json": models}
        return httpx.Response(models_status, request=httpx.Request("GET", url), **kind)

    async def post(self_client, url, headers=None, json=None, **kw):
        status, body = chat
        return httpx.Response(status, json=body, request=httpx.Request("POST", url))
    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    monkeypatch.setattr(httpx.AsyncClient, "post", post)


def _test_custom(monkeypatch, model="m"):
    monkeypatch.setitem(pm.settings_manager.settings["providers"], "custom", {
        "name": "Custom", "type": "openai_compatible", "base_url": "http://x/v1", "api_key": "k", "model": model})
    return asyncio.run(pm.provider_manager.test_connection("custom"))


ANSWER = (200, {"choices": [{"message": {"content": "OK"}}]})


def test_model_list_shapes(monkeypatch):
    p = {"type": "openai_compatible", "base_url": "http://x/v1"}
    for reply in ({"data": [{"id": "b"}, {"id": "a"}]}, [{"id": "b"}, {"id": "a"}]):  # Together sends a bare list
        _serve(monkeypatch, reply)
        assert asyncio.run(pm.provider_manager._fetch_model_ids(p)) == ["a", "b"]


def test_connection_is_judged_by_a_real_answer(monkeypatch):
    _serve(monkeypatch, {"data": [{"id": "other"}]}, ANSWER)
    assert _test_custom(monkeypatch)["success"]  # aliases and Azure deployments work without being listed
    _serve(monkeypatch, {}, ANSWER, models_status=404)
    assert _test_custom(monkeypatch)["success"]  # server without a model list
    assert "model" in _test_custom(monkeypatch, model="")["message"]
    _serve(monkeypatch, {"data": [{"id": "m"}]}, (401, {"error": {"message": "bad key"}}))
    r = _test_custom(monkeypatch)  # public model list, wrong key
    assert not r["success"] and "bad key" in r["message"] and "key works" not in r["message"]
    _serve(monkeypatch, "<html>hello</html>")
    r = _test_custom(monkeypatch)
    assert not r["success"] and "/v1" in r["message"]


def test_every_provider_is_usable():
    from backend.config import DEFAULT_PROVIDERS
    for pid, p in DEFAULT_PROVIDERS.items():
        assert p["type"] in pm.ADAPTERS, pid
        assert p["api_key"] == "", f"{pid} ships with a key"
        if p["needs_key"]:
            assert p["base_url"].startswith("https://") and p["key_url"].startswith("https://"), pid


def test_ollama_cloud_is_a_normal_cloud_service(monkeypatch):
    """Only the local server needs the num_ctx workaround; the cloud runs models at full context."""
    from backend.config import DEFAULT_PROVIDERS
    cap = _Capture({"choices": [{"message": {"content": "hi"}}]}).install(monkeypatch)
    p = {"id": "ollama_cloud", **DEFAULT_PROVIDERS["ollama_cloud"], "model": "m", "api_key": "k"}
    assert asyncio.run(pm.provider_manager.complete("sys", TRANSCRIPT, TOOLS_SUBSET, p))["text"] == "hi"
    assert cap.url == "https://ollama.com/v1/chat/completions" and cap.headers["Authorization"] == "Bearer k"
    assert "options" not in cap.body


def test_ollama_uses_its_own_api_with_room_for_the_goal(monkeypatch):
    cap = _Capture({"model": "q", "done_reason": "stop", "message": {"content": "", "tool_calls": [
        {"function": {"name": "Unity_GetProjectVersion", "arguments": {"a": 1}}}]}})
    cap.install(monkeypatch)
    p = {"id": "ollama", "type": "openai_compatible", "base_url": "http://localhost:11434/v1", "model": "q"}
    out = asyncio.run(pm.provider_manager.complete("sys", TRANSCRIPT, TOOLS, p))
    assert cap.url == "http://localhost:11434/api/chat" and cap.body["options"]["num_ctx"] == 16384
    roles = [m["role"] for m in cap.body["messages"]]
    assert roles == ["system", "user", "assistant", "tool", "user"]
    assert cap.body["messages"][1]["images"] == ["UE5H"] and cap.body["messages"][4]["images"] == ["SlBH"]
    assert cap.body["messages"][2]["tool_calls"][0]["function"]["arguments"] == {"name": "Box"}
    assert out["tool_calls"][0]["args"] == {"a": 1} and out["tool_calls"][0]["id"]
    long = TRANSCRIPT + [{"role": "user", "text": "x" * 60000}]
    asyncio.run(pm.provider_manager.complete("sys", long, TOOLS, p))
    assert cap.body["options"]["num_ctx"] == 32768
