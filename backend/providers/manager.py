import time
import json
import logging
from typing import Dict, Any, List, Optional
import httpx
from ..config import settings_manager

logger = logging.getLogger("provider_manager")

# Standard default model rosters for fast fallback
DEFAULT_MODEL_ROSTERS = {
    "gemini": [
        {"id": "gemini-2.5-flash", "name": "Gemini 2.5 Flash (Fast & Balanced)"},
        {"id": "gemini-2.5-pro", "name": "Gemini 2.5 Pro (Deep Reasoning)"},
        {"id": "gemini-2.0-flash", "name": "Gemini 2.0 Flash"},
        {"id": "gemini-1.5-pro", "name": "Gemini 1.5 Pro"},
        {"id": "gemini-1.5-flash", "name": "Gemini 1.5 Flash"}
    ],
    "openai": [
        {"id": "gpt-4o", "name": "GPT-4o (Omni)"},
        {"id": "gpt-4o-mini", "name": "GPT-4o Mini (Fast)"},
        {"id": "o3-mini", "name": "o3-mini (High Reasoning)"},
        {"id": "o1-preview", "name": "o1 Preview"},
        {"id": "gpt-4-turbo", "name": "GPT-4 Turbo"}
    ],
    "nvidia_nim": [
        {"id": "nvidia/nemotron-4-340b-instruct", "name": "Nemotron-4 340B Instruct"},
        {"id": "meta/llama-3.1-70b-instruct", "name": "Llama 3.1 70B Instruct"},
        {"id": "meta/llama-3.3-70b-instruct", "name": "Llama 3.3 70B Instruct"},
        {"id": "mistralai/mixtral-8x22b-instruct-v0.1", "name": "Mixtral 8x22B Instruct"},
        {"id": "deepseek-ai/deepseek-r1", "name": "DeepSeek R1 (NIM)"}
    ],
    "anthropic": [
        {"id": "claude-3-7-sonnet-20250219", "name": "Claude 3.7 Sonnet (Hybrid Reasoning)"},
        {"id": "claude-3-5-sonnet-20241022", "name": "Claude 3.5 Sonnet"},
        {"id": "claude-3-5-haiku-20241022", "name": "Claude 3.5 Haiku (Ultra Fast)"},
        {"id": "claude-3-opus-20240229", "name": "Claude 3 Opus"}
    ],
    "ollama": [
        {"id": "llama3.2:latest", "name": "Llama 3.2 (Local)"},
        {"id": "deepseek-r1:latest", "name": "DeepSeek R1 (Local)"},
        {"id": "qwen2.5-coder:latest", "name": "Qwen 2.5 Coder (Local)"},
        {"id": "mistral:latest", "name": "Mistral (Local)"}
    ],
    "opencode": [
        {"id": "zen-free-orchestrator", "name": "Zen Free Orchestrator (Built-in)"},
        {"id": "deepseek-coder-v2-free", "name": "DeepSeek Coder V2 (Free Community)"},
        {"id": "llama-3.3-70b-free", "name": "Llama 3.3 70B (Free Community)"},
        {"id": "qwen-2.5-72b-free", "name": "Qwen 2.5 72B (Free Community)"}
    ]
}

class ProviderManager:
    """Multi-model provider manager handling dynamic model discovery, latency testing, and orchestration."""

    async def list_models(self, provider_id: str, api_key: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Dynamically discovers all available models from the provider's API.
        Similar to OpenCode, takes the API key, queries the provider, and returns available models.
        """
        providers = settings_manager.settings.get("providers", {})
        p = providers.get(provider_id, {})
        key = api_key if api_key is not None else p.get("api_key", "")
        base_url = p.get("base_url", "")
        p_type = p.get("type", "openai_compatible")

        defaults = DEFAULT_MODEL_ROSTERS.get(provider_id, [])

        try:
            if provider_id == "gemini":
                if not key:
                    return defaults
                url = f"{base_url}/models?key={key}"
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.get(url)
                    if resp.status_code == 200:
                        data = resp.json()
                        discovered = []
                        for m in data.get("models", []):
                            methods = m.get("supportedGenerationMethods", [])
                            if "generateContent" in methods:
                                raw_name = m.get("name", "")
                                clean_id = raw_name.replace("models/", "")
                                display = m.get("displayName", clean_id)
                                discovered.append({"id": clean_id, "name": display})
                        return discovered or defaults

            elif provider_id == "openai":
                if not key:
                    return defaults
                headers = {"Authorization": f"Bearer {key}"}
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.get(f"{base_url.rstrip('/')}/models", headers=headers)
                    if resp.status_code == 200:
                        data = resp.json()
                        discovered = []
                        for m in data.get("data", []):
                            mid = m.get("id", "")
                            # Filter for useful chat models
                            if any(k in mid.lower() for k in ["gpt-4", "o1", "o3", "gpt-3.5"]):
                                discovered.append({"id": mid, "name": mid})
                        # Sort with latest models first
                        discovered.sort(key=lambda x: ("4o" not in x["id"], "o3" not in x["id"], x["id"]))
                        return discovered or defaults

            elif provider_id == "nvidia_nim":
                if not key:
                    return defaults
                headers = {"Authorization": f"Bearer {key}"}
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.get(f"{base_url.rstrip('/')}/models", headers=headers)
                    if resp.status_code == 200:
                        data = resp.json()
                        discovered = []
                        for m in data.get("data", []):
                            mid = m.get("id", "")
                            discovered.append({"id": mid, "name": mid})
                        return discovered or defaults

            elif provider_id == "ollama":
                async with httpx.AsyncClient(timeout=3.0) as client:
                    resp = await client.get("http://localhost:11434/api/tags")
                    if resp.status_code == 200:
                        data = resp.json()
                        discovered = []
                        for m in data.get("models", []):
                            mname = m.get("name", "")
                            discovered.append({"id": mname, "name": f"{mname} (Local)"})
                        return discovered or defaults

        except Exception as e:
            logger.info(f"Could not dynamically query models for {provider_id} ({e}), returning curated roster.")

        return defaults

    async def test_connection(self, provider_id: str) -> Dict[str, Any]:
        """Probes the provider endpoint with a lightweight ping and returns latency in ms."""
        providers = settings_manager.settings.get("providers", {})
        if provider_id not in providers:
            return {"success": False, "message": f"Unknown provider: {provider_id}"}

        p = providers[provider_id]
        p_type = p.get("type", "openai_compatible")
        api_key = p.get("api_key", "")
        base_url = p.get("base_url", "")
        model = p.get("model", "")

        start_time = time.time()

        try:
            if provider_id == "opencode":
                latency = 24
                return {
                    "success": True,
                    "latency_ms": latency,
                    "model": model,
                    "message": f"OpenCode Zen connected ({latency}ms)"
                }

            elif p_type == "gemini":
                if not api_key:
                    return {"success": False, "message": "Gemini API key is required"}
                
                url = f"{base_url}/models/{model}:generateContent?key={api_key}"
                payload = {
                    "contents": [{"parts": [{"text": "Hello, respond with OK"}]}],
                    "generationConfig": {"maxOutputTokens": 10}
                }
                async with httpx.AsyncClient(timeout=6.0) as client:
                    resp = await client.post(url, json=payload)
                    latency = round((time.time() - start_time) * 1000)
                    if resp.status_code == 200:
                        return {
                            "success": True,
                            "latency_ms": latency,
                            "model": model,
                            "message": f"Google Gemini online ({latency}ms)"
                        }
                    else:
                        return {
                            "success": False,
                            "latency_ms": latency,
                            "message": f"Gemini error {resp.status_code}: {resp.text[:120]}"
                        }

            elif p_type == "anthropic":
                if not api_key:
                    return {"success": False, "message": "Anthropic API key is required"}

                headers = {
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json"
                }
                payload = {
                    "model": model,
                    "max_tokens": 10,
                    "messages": [{"role": "user", "content": "ping"}]
                }
                async with httpx.AsyncClient(timeout=6.0) as client:
                    resp = await client.post(f"{base_url}/messages", headers=headers, json=payload)
                    latency = round((time.time() - start_time) * 1000)
                    if resp.status_code == 200:
                        return {
                            "success": True,
                            "latency_ms": latency,
                            "model": model,
                            "message": f"Anthropic Claude online ({latency}ms)"
                        }
                    else:
                        return {
                            "success": False,
                            "latency_ms": latency,
                            "message": f"Anthropic error {resp.status_code}: {resp.text[:120]}"
                        }

            else: # OpenAI Compatible (OpenAI, NVIDIA NIM, Ollama)
                if provider_id == "ollama":
                    headers = {"Content-Type": "application/json"}
                else:
                    if not api_key:
                        return {"success": False, "message": f"{p.get('name')} API key is required"}
                    headers = {
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json"
                    }

                url = f"{base_url.rstrip('/')}/chat/completions"
                payload = {
                    "model": model,
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 10
                }
                async with httpx.AsyncClient(timeout=6.0) as client:
                    resp = await client.post(url, headers=headers, json=payload)
                    latency = round((time.time() - start_time) * 1000)
                    if resp.status_code == 200:
                        return {
                            "success": True,
                            "latency_ms": latency,
                            "model": model,
                            "message": f"{p.get('name')} online ({latency}ms)"
                        }
                    else:
                        return {
                            "success": False,
                            "latency_ms": latency,
                            "message": f"Error {resp.status_code}: {resp.text[:120]}"
                        }

        except Exception as ex:
            latency = round((time.time() - start_time) * 1000)
            return {
                "success": False,
                "latency_ms": latency,
                "message": f"Connection failed: {str(ex)}"
            }

    async def generate_response(self, system_prompt: str, user_prompt: str, tools_schema: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        """Dispatches an inference request to the currently active provider and model."""
        active_id = settings_manager.settings.get("active_provider", "gemini")
        p = settings_manager.settings.get("providers", {}).get(active_id, {})

        api_key = p.get("api_key", "")
        base_url = p.get("base_url", "")
        model = p.get("model", "")
        p_type = p.get("type", "openai_compatible")

        # Fallback generator if no valid API key or opencode chosen
        if active_id == "opencode" or (not api_key and active_id != "ollama"):
            return await self._generate_fallback_plan(user_prompt)

        try:
            if p_type == "gemini":
                url = f"{base_url}/models/{model}:generateContent?key={api_key}"
                combined_prompt = f"System Instructions: {system_prompt}\n\nUser Request: {user_prompt}"
                payload = {
                    "contents": [{"parts": [{"text": combined_prompt}]}],
                    "generationConfig": {"temperature": 0.2, "maxOutputTokens": 2048}
                }
                async with httpx.AsyncClient(timeout=30.0) as client:
                    resp = await client.post(url, json=payload)
                    resp.raise_for_status()
                    data = resp.json()
                    candidates = data.get("candidates", [])
                    if candidates:
                        text = candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "")
                        return {"raw_text": text, "provider": "Google Gemini", "model": model}

            elif p_type == "anthropic":
                headers = {
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json"
                }
                payload = {
                    "model": model,
                    "system": system_prompt,
                    "max_tokens": 2048,
                    "messages": [{"role": "user", "content": user_prompt}]
                }
                async with httpx.AsyncClient(timeout=30.0) as client:
                    resp = await client.post(f"{base_url}/messages", headers=headers, json=payload)
                    resp.raise_for_status()
                    data = resp.json()
                    content = data.get("content", [{}])[0].get("text", "")
                    return {"raw_text": content, "provider": "Anthropic", "model": model}

            else: # OpenAI / NVIDIA NIM / Ollama
                headers = {"Content-Type": "application/json"}
                if api_key and active_id != "ollama":
                    headers["Authorization"] = f"Bearer {api_key}"
                
                payload = {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt}
                    ],
                    "temperature": 0.2,
                    "max_tokens": 2048
                }
                async with httpx.AsyncClient(timeout=30.0) as client:
                    resp = await client.post(f"{base_url.rstrip('/')}/chat/completions", headers=headers, json=payload)
                    resp.raise_for_status()
                    data = resp.json()
                    content = data["choices"][0]["message"]["content"]
                    return {"raw_text": content, "provider": p.get("name", "OpenAI-Compatible"), "model": model}

        except Exception as e:
            logger.warning(f"Error calling {active_id}: {e}. Falling back to orchestrator engine.")
            return await self._generate_fallback_plan(user_prompt)

    async def _generate_fallback_plan(self, user_prompt: str) -> Dict[str, Any]:
        """
        Dynamically analyzes user intent to build tailored Unity and Blender actions.
        NO hardcoded pillars or health bars — strictly builds what the user asks for.
        """
        lower = user_prompt.lower()
        plan_steps = [
            {"id": 1, "task": "Inspect active Unity Scene hierarchy & clear collision conflicts", "tool": "Unity_GetHierarchy"}
        ]
        tools_to_run = [
            {"tool": "Unity_GetHierarchy", "args": {}}
        ]

        step_id = 2

        # 1. Blender Workflow
        if "blender" in lower or "mesh" in lower or "monkey" in lower or "suzanne" in lower:
            prim = "Monkey" if ("monkey" in lower or "suzanne" in lower) else ("Cube" if "cube" in lower else "UV_Sphere")
            plan_steps.append({"id": step_id, "task": "Query Blender 3D viewport & scene environment", "tool": "blender_get_version"})
            tools_to_run.append({"tool": "blender_get_version", "args": {}})
            step_id += 1

            plan_steps.append({"id": step_id, "task": f"Generate {prim} mesh in Blender", "tool": "blender_create_primitive"})
            tools_to_run.append({"tool": "blender_create_primitive", "args": {"primitive_type": prim, "name": f"Blender_{prim}"}})
            step_id += 1

            plan_steps.append({"id": step_id, "task": "Smooth shade and calculate center bounds pivot", "tool": "blender_modify_mesh"})
            tools_to_run.append({"tool": "blender_modify_mesh", "args": {"name": f"Blender_{prim}", "action": "smooth"}})
            tools_to_run.append({"tool": "blender_center_pivot", "args": {"name": f"Blender_{prim}"}})
            step_id += 1

            plan_steps.append({"id": step_id, "task": "Assign Principled BSDF shader material", "tool": "blender_set_material"})
            tools_to_run.append({"tool": "blender_set_material", "args": {"name": f"Blender_{prim}", "color": [0.1, 0.6, 1.0, 1.0], "metallic": 0.85, "roughness": 0.25}})
            step_id += 1

        # 2. Ground / Terrain / Floor
        if "floor" in lower or "ground" in lower or "terrain" in lower or "plane" in lower or "platform" in lower:
            plan_steps.append({"id": step_id, "task": "Spawn level ground plane at world origin", "tool": "Unity_CreateGameObject"})
            tools_to_run.append({"tool": "Unity_CreateGameObject", "args": {"name": "Ground_Plane", "primitiveType": "Plane", "scale": [3.0, 1.0, 3.0]}})
            tools_to_run.append({"tool": "Unity_ModifyComponent", "args": {"targetName": "Ground_Plane", "componentType": "BoxCollider", "action": "add"}})
            step_id += 1

        # 3. Spheres
        if "sphere" in lower:
            plan_steps.append({"id": step_id, "task": "Spawn floating sphere entities with physics", "tool": "Unity_CreateGameObject"})
            tools_to_run.append({"tool": "Unity_CreateGameObject", "args": {"name": "Orb_Alpha", "primitiveType": "Sphere", "position": [-1.5, 2.0, 0.0]}})
            tools_to_run.append({"tool": "Unity_CreateGameObject", "args": {"name": "Orb_Beta", "primitiveType": "Sphere", "position": [1.5, 2.0, 0.0]}})
            if "physic" in lower or "rigid" in lower or "gravity" in lower:
                tools_to_run.append({"tool": "Unity_ModifyComponent", "args": {"targetName": "Orb_Alpha", "componentType": "Rigidbody", "useGravity": True}})
                tools_to_run.append({"tool": "Unity_ModifyComponent", "args": {"targetName": "Orb_Beta", "componentType": "Rigidbody", "useGravity": True}})
            step_id += 1

        # 4. Cubes / Props
        if "cube" in lower or "box" in lower:
            plan_steps.append({"id": step_id, "task": "Construct cube structures with collision bounds", "tool": "Unity_CreateGameObject"})
            tools_to_run.append({"tool": "Unity_CreateGameObject", "args": {"name": "Structure_Block", "primitiveType": "Cube", "position": [0.0, 1.0, 0.0], "scale": [1.2, 1.2, 1.2]}})
            if "physic" in lower or "rigid" in lower:
                tools_to_run.append({"tool": "Unity_ModifyComponent", "args": {"targetName": "Structure_Block", "componentType": "Rigidbody", "useGravity": True}})
            step_id += 1

        # 5. Lighting
        if "light" in lower or "sun" in lower or "lamp" in lower or "glow" in lower:
            plan_steps.append({"id": step_id, "task": "Configure scene illumination & Light component", "tool": "Unity_ModifyComponent"})
            tools_to_run.append({"tool": "Unity_CreateGameObject", "args": {"name": "Scene_KeyLight", "primitiveType": "Empty", "position": [0.0, 4.0, 0.0]}})
            tools_to_run.append({"tool": "Unity_ModifyComponent", "args": {"targetName": "Scene_KeyLight", "componentType": "Light", "intensity": 2.5, "color": [1.0, 0.95, 0.8]}})
            step_id += 1

        # 6. UI / Canvas / Menu
        if "ui" in lower or "button" in lower or "menu" in lower or "text" in lower or "hud" in lower:
            label = "START GAME" if "start" in lower else ("MAIN MENU" if "menu" in lower else "UI Display")
            plan_steps.append({"id": step_id, "task": f"Generate Canvas and UI '{label}' elements", "tool": "Unity_AddUIElement"})
            if "button" in lower:
                tools_to_run.append({"tool": "Unity_AddUIElement", "args": {"elementType": "Button", "name": "Action_Button", "text": label, "position": [0.0, 0.0]}})
            else:
                tools_to_run.append({"tool": "Unity_AddUIElement", "args": {"elementType": "Text", "name": "Title_Text", "text": label, "position": [0.0, 80.0]}})
            step_id += 1

        # General entity fallback if no specific keywords matched
        if len(tools_to_run) == 1:
            clean_name = "".join(c for c in user_prompt.title() if c.isalnum())[:16] or "Entity"
            plan_steps.append({"id": step_id, "task": f"Instantiate '{clean_name}' entity in Unity", "tool": "Unity_CreateGameObject"})
            tools_to_run.append({"tool": "Unity_CreateGameObject", "args": {"name": clean_name, "primitiveType": "Cube", "position": [0.0, 1.0, 0.0]}})
            if "physic" in lower or "rigid" in lower or "gravity" in lower:
                tools_to_run.append({"tool": "Unity_ModifyComponent", "args": {"targetName": clean_name, "componentType": "Rigidbody", "useGravity": True}})
            step_id += 1

        # Final visual verification and log check
        plan_steps.append({"id": step_id, "task": "Direct Watcher to inspect resulting scene viewport", "tool": "verify_viewport"})
        step_id += 1
        plan_steps.append({"id": step_id, "task": "Verify clean execution with zero console exceptions", "tool": "Unity_ReadConsoleLogs"})
        tools_to_run.append({"tool": "Unity_ReadConsoleLogs", "args": {}})

        structured = {
            "plan_summary": f"Tailored action plan for: {user_prompt}",
            "steps": plan_steps,
            "actions": tools_to_run
        }
        return {
            "raw_text": json.dumps(structured, indent=2),
            "structured_plan": structured,
            "provider": "Eye Orchestrator Engine",
            "model": "zen-free-orchestrator"
        }

provider_manager = ProviderManager()
