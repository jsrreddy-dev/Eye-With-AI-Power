import copy
import json
import os
import sys
import threading
from pathlib import Path
from typing import Any, Dict

ROOT_DIR = Path(__file__).resolve().parent.parent
# The packaged app keeps user data outside its own folder: updating must not lose it, and a shared copy must not contain keys.
DATA_DIR = (Path(os.environ.get("LOCALAPPDATA", Path.home())) / "EyeWithAIPower") if getattr(sys, "frozen", False) else ROOT_DIR
CONFIG_DIR = Path(os.environ.get("EYE_CONFIG_DIR", DATA_DIR / "config"))
CONFIG_FILE = CONFIG_DIR / "providers.json"


def _cloud(name: str, env: str, base_url: str, key_url: str) -> Dict[str, Any]:
    """An OpenAI-compatible cloud service. No default model: the user picks from the live list, so it can't go stale."""
    return {"name": name, "type": "openai_compatible", "api_key": os.getenv(env, ""), "base_url": base_url, "model": "",
            "is_local": False, "needs_key": True, "key_url": key_url}


# "type" picks the adapter in providers/manager.py.
DEFAULT_PROVIDERS: Dict[str, Dict[str, Any]] = {
    "offline": {
        "name": "Offline (built-in, no AI)",
        "type": "offline",
        "api_key": "",
        "base_url": "",
        "model": "keyword-planner",
        "is_local": True,
        "needs_key": False,
        "key_url": "",
    },
    "gemini": {
        "name": "Google Gemini",
        "type": "gemini",
        "api_key": os.getenv("GEMINI_API_KEY", ""),
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "model": "gemini-2.5-flash",
        "is_local": False,
        "needs_key": True,
        "key_url": "https://aistudio.google.com/apikey",
    },
    "anthropic": {
        "name": "Anthropic Claude",
        "type": "anthropic",
        "api_key": os.getenv("ANTHROPIC_API_KEY", ""),
        "base_url": "https://api.anthropic.com",
        "model": "claude-opus-5-5",
        "is_local": False,
        "needs_key": True,
        "key_url": "https://platform.claude.com/settings/keys",
    },
    "openai": {
        "name": "OpenAI",
        "type": "openai_compatible",
        "api_key": os.getenv("OPENAI_API_KEY", ""),
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o",
        "is_local": False,
        "needs_key": True,
        "key_url": "https://platform.openai.com/api-keys",
    },
    "openrouter": {
        "name": "OpenRouter (many models)",
        "type": "openai_compatible",
        "api_key": os.getenv("OPENROUTER_API_KEY", ""),
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openrouter/auto",
        "is_local": False,
        "needs_key": True,
        "key_url": "https://openrouter.ai/keys",
    },
    "nvidia_nim": {
        "name": "NVIDIA NIM",
        "type": "openai_compatible",
        "api_key": os.getenv("NVIDIA_API_KEY", ""),
        "base_url": "https://integrate.api.nvidia.com/v1",
        "model": "meta/llama-3.3-70b-instruct",
        "is_local": False,
        "needs_key": True,
        "key_url": "https://build.nvidia.com/",
    },
    "ollama_cloud": _cloud("Ollama Cloud", "OLLAMA_API_KEY", "https://ollama.com/v1", "https://ollama.com/settings/keys"),
    "xai": _cloud("xAI Grok", "XAI_API_KEY", "https://api.x.ai/v1", "https://console.x.ai"),
    "deepseek": _cloud("DeepSeek", "DEEPSEEK_API_KEY", "https://api.deepseek.com/v1", "https://platform.deepseek.com/api_keys"),
    "mistral": _cloud("Mistral", "MISTRAL_API_KEY", "https://api.mistral.ai/v1", "https://console.mistral.ai/api-keys"),
    "groq": _cloud("Groq", "GROQ_API_KEY", "https://api.groq.com/openai/v1", "https://console.groq.com/keys"),
    "cerebras": _cloud("Cerebras", "CEREBRAS_API_KEY", "https://api.cerebras.ai/v1", "https://cloud.cerebras.ai"),
    "together": _cloud("Together AI", "TOGETHER_API_KEY", "https://api.together.xyz/v1", "https://api.together.ai/settings/api-keys"),
    "fireworks": _cloud("Fireworks AI", "FIREWORKS_API_KEY", "https://api.fireworks.ai/inference/v1",
                        "https://app.fireworks.ai/settings/users/api-keys"),
    "cohere": _cloud("Cohere", "COHERE_API_KEY", "https://api.cohere.ai/compatibility/v1", "https://dashboard.cohere.com/api-keys"),
    "huggingface": _cloud("Hugging Face", "HF_TOKEN", "https://router.huggingface.co/v1", "https://huggingface.co/settings/tokens"),
    "moonshot": _cloud("Moonshot Kimi", "MOONSHOT_API_KEY", "https://api.moonshot.ai/v1", "https://platform.moonshot.ai/console/api-keys"),
    "zai": _cloud("Z.ai GLM", "ZAI_API_KEY", "https://api.z.ai/api/paas/v4", "https://z.ai/manage-apikey/apikey-list"),
    "qwen": _cloud("Alibaba Qwen (international)", "DASHSCOPE_API_KEY", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
                   "https://modelstudio.console.alibabacloud.com"),
    "minimax": _cloud("MiniMax", "MINIMAX_API_KEY", "https://api.minimax.io/v1", "https://platform.minimax.io"),
    "sambanova": _cloud("SambaNova", "SAMBANOVA_API_KEY", "https://api.sambanova.ai/v1", "https://cloud.sambanova.ai/apis"),
    "deepinfra": _cloud("DeepInfra", "DEEPINFRA_API_KEY", "https://api.deepinfra.com/v1/openai", "https://deepinfra.com/dash/api_keys"),
    "nebius": _cloud("Nebius", "NEBIUS_API_KEY", "https://api.tokenfactory.nebius.com/v1", "https://tokenfactory.nebius.com"),
    "novita": _cloud("Novita AI", "NOVITA_API_KEY", "https://api.novita.ai/openai/v1", "https://novita.ai/settings/key-management"),
    "siliconflow": _cloud("SiliconFlow", "SILICONFLOW_API_KEY", "https://api.siliconflow.com/v1", "https://cloud.siliconflow.com/account/ak"),
    "vercel": _cloud("Vercel AI Gateway (many models)", "AI_GATEWAY_API_KEY", "https://ai-gateway.vercel.sh/v1", "https://vercel.com/ai-gateway"),
    "meta": _cloud("Meta", "META_MODEL_API_KEY", "https://api.meta.ai/v1", "https://dev.meta.ai"),
    "stepfun": _cloud("StepFun (global)", "STEPFUN_API_KEY", "https://api.stepfun.ai/v1", "https://platform.stepfun.ai/interface-key"),
    "xiaomi": _cloud("Xiaomi MiMo", "XIAOMI_API_KEY", "https://api.xiaomimimo.com/v1", "https://platform.xiaomimimo.com"),
    "inception": _cloud("Inception Mercury", "INCEPTION_API_KEY", "https://api.inceptionlabs.ai/v1",
                        "https://platform.inceptionlabs.ai/dashboard/api-keys"),
    "upstage": _cloud("Upstage Solar", "UPSTAGE_API_KEY", "https://api.upstage.ai/v1", "https://console.upstage.ai/api-keys"),
    "arcee": _cloud("Arcee AI", "ARCEE_API_KEY", "https://api.arcee.ai/api/v1", "https://chat.arcee.ai/api/platform"),
    "byteplus": _cloud("BytePlus ModelArk", "BYTEPLUS_API_KEY", "https://ark.ap-southeast.bytepluses.com/api/v3",
                       "https://console.byteplus.com/ark/apiKey"),
    "opencode_ai": _cloud("OpenCode (many models)", "OPENCODE_API_KEY", "https://opencode.ai/inference/openai/v1",
                          "https://opencode.ai/console"),
    "requesty": _cloud("Requesty (many models)", "REQUESTY_API_KEY", "https://router.requesty.ai/v1", "https://app.requesty.ai"),
    "poe": _cloud("Poe (many models)", "POE_API_KEY", "https://api.poe.com/v1", "https://poe.com/api/keys"),
    "kilo": _cloud("Kilo Gateway (many models)", "KILO_API_KEY", "https://api.kilo.ai/api/gateway", "https://app.kilo.ai"),
    "venice": _cloud("Venice AI", "VENICE_API_KEY", "https://api.venice.ai/api/v1", "https://venice.ai/settings/api"),
    "baseten": _cloud("Baseten", "BASETEN_API_KEY", "https://inference.baseten.co/v1", "https://app.baseten.co/settings/api_keys"),
    "coreweave": _cloud("CoreWeave (W&B Inference)", "WANDB_API_KEY", "https://api.inference.wandb.ai/v1", "https://wandb.ai/authorize"),
    "crusoe": _cloud("Crusoe", "CRUSOE_API_KEY", "https://api.inference.crusoecloud.com/v1", "https://console.crusoecloud.com"),
    "gmi": _cloud("GMI Cloud", "GMICLOUD_API_KEY", "https://api.gmi-serving.com/v1", "https://console.gmicloud.ai"),
    "friendli": _cloud("Friendli", "FRIENDLI_TOKEN", "https://api.friendli.ai/serverless/v1", "https://friendli.ai/suite"),
    "ionet": _cloud("io.net", "IOINTELLIGENCE_API_KEY", "https://api.intelligence.io.solutions/api/v1", "https://ai.io.net/ai/api-keys"),
    "chutes": _cloud("Chutes", "CHUTES_API_KEY", "https://llm.chutes.ai/v1", "https://chutes.ai/app/api"),
    "digitalocean": _cloud("DigitalOcean", "DIGITALOCEAN_ACCESS_TOKEN", "https://inference.do-ai.run/v1",
                           "https://cloud.digitalocean.com/gen-ai/model-access-keys"),
    "vultr": _cloud("Vultr", "VULTR_API_KEY", "https://api.vultrinference.com/v1", "https://my.vultr.com/inference/"),
    "scaleway": _cloud("Scaleway", "SCALEWAY_API_KEY", "https://api.scaleway.ai/v1", "https://console.scaleway.com/iam/api-keys"),
    "ovhcloud": _cloud("OVHcloud", "OVHCLOUD_API_KEY", "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1",
                       "https://www.ovhcloud.com/en/public-cloud/ai-endpoints/"),
    "ollama": {
        "name": "Ollama (local)",
        "type": "openai_compatible",
        "api_key": "",
        "base_url": "http://localhost:11434/v1",
        "model": "",  # the UI picks one that is installed
        "is_local": True,
        "needs_key": False,
        "key_url": "https://ollama.com/download",
    },
    "lmstudio": {
        "name": "LM Studio (local)",
        "type": "openai_compatible",
        "api_key": "",
        "base_url": "http://localhost:1234/v1",
        "model": "",
        "is_local": True,
        "needs_key": False,
        "key_url": "https://lmstudio.ai/",
    },
    "custom": {
        "name": "Any other (OpenAI-compatible)",
        "type": "openai_compatible",
        "api_key": "",
        "base_url": "",
        "model": "",
        "is_local": False,
        "needs_key": False,
        "key_url": "",
    },
}

DEFAULT_WATCHER = {
    "fps": 2.0,
    "diff_threshold": 4.0,
    "console_red_alert": True,
    "play_mode_detection": True,
}

DEFAULT_AGENT = {
    "max_steps": 25,
    # Lets the agent run Python in Blender / write C# scripts into Unity. Off until the user opts in.
    "allow_code_execution": False,
    # Send screenshots of the watched window to vision-capable models.
    "use_vision": True,
}

DEFAULT_ENGINES = {
    "unity_port": 8080,
    "blender_port": 9876,
    "recent_unity_projects": [],
}

# Old ids from earlier versions of this app.
_RENAMED_PROVIDERS = {"opencode": "offline"}
# Saved models that were defaults in earlier versions and have since been retired (prefix match).
_RETIRED_MODELS = {"anthropic": ("claude-3", "claude-2", "claude-instant")}


def _mask(key: str) -> str:
    if not key:
        return ""
    return f"••••{key[-4:]}" if len(key) > 8 else "••••"


def _looks_masked(value: str) -> bool:
    return "•" in value or "..." in value


class SettingsManager:
    def __init__(self, config_file: Path = CONFIG_FILE):
        self.config_file = Path(config_file)
        self._lock = threading.RLock()
        self.settings = self._load()

    def _defaults(self) -> Dict[str, Any]:
        return {
            "active_provider": "offline",
            "providers": copy.deepcopy(DEFAULT_PROVIDERS),
            "watcher": dict(DEFAULT_WATCHER),
            "agent": dict(DEFAULT_AGENT),
            "engines": copy.deepcopy(DEFAULT_ENGINES),
        }

    def _load(self) -> Dict[str, Any]:
        settings = self._defaults()
        if not self.config_file.exists():
            return settings
        try:
            data = json.loads(self.config_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return settings

        for old_id, saved in (data.get("providers") or {}).items():
            pid = _RENAMED_PROVIDERS.get(old_id, old_id)
            if pid == "offline":
                continue  # nothing user-editable in the offline planner
            base = settings["providers"].setdefault(pid, {"name": pid, "type": "openai_compatible"})
            for field in ("api_key", "base_url", "model", "name"):
                value = saved.get(field)
                if value is None or (field == "api_key" and not value):
                    continue  # an empty saved key must not hide one from the environment
                if field == "name" and pid in DEFAULT_PROVIDERS:
                    continue
                if field == "model" and str(value).startswith(_RETIRED_MODELS.get(pid, ())):
                    continue
                base[field] = value

        active = _RENAMED_PROVIDERS.get(data.get("active_provider"), data.get("active_provider"))
        if active in settings["providers"]:
            settings["active_provider"] = active
        for section in ("watcher", "agent", "engines"):
            if isinstance(data.get(section), dict):
                settings[section].update(data[section])
        return settings

    def save(self):
        with self._lock:
            self.config_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.config_file.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self.settings, indent=2), encoding="utf-8")
            os.replace(tmp, self.config_file)  # atomic: a crash mid-write can't corrupt the file

    def active_provider(self) -> Dict[str, Any]:
        pid = self.settings.get("active_provider", "offline")
        return {"id": pid, **self.settings["providers"].get(pid, DEFAULT_PROVIDERS["offline"])}

    def get_public_settings(self) -> Dict[str, Any]:
        """Settings safe to send to the UI: API keys never leave the backend."""
        with self._lock:
            safe_providers = {}
            for pid, p in self.settings["providers"].items():
                key = p.get("api_key", "")
                public = {k: v for k, v in p.items() if k != "api_key"}
                public["api_key_masked"] = _mask(key)
                public["has_key"] = bool(key)
                safe_providers[pid] = public
            return {
                "active_provider": self.settings.get("active_provider", "offline"),
                "providers": safe_providers,
                "watcher": dict(self.settings["watcher"]),
                "agent": dict(self.settings["agent"]),
                "engines": copy.deepcopy(self.settings["engines"]),
            }

    def update_provider(self, provider_id: str, updates: Dict[str, Any]):
        with self._lock:
            if provider_id == "offline":
                return
            p = self.settings["providers"].setdefault(provider_id, {"name": provider_id, "type": "openai_compatible"})
            for field in ("api_key", "base_url", "model"):
                value = updates.get(field)
                if value is None:
                    continue
                value = str(value).strip()
                if field == "api_key" and _looks_masked(value):
                    continue  # the UI echoed the masked placeholder back
                p[field] = value
            self.save()

    def set_active_provider(self, provider_id: str) -> bool:
        with self._lock:
            if provider_id not in self.settings["providers"]:
                return False
            self.settings["active_provider"] = provider_id
            self.save()
            return True

    def set_provider_model(self, provider_id: str, model_name: str):
        self.update_provider(provider_id, {"model": model_name})

    def update_section(self, section: str, updates: Dict[str, Any]):
        with self._lock:
            target = self.settings[section]
            for k, v in updates.items():
                if k in target:
                    target[k] = v
            self.save()

    def update_watcher_settings(self, updates: Dict[str, Any]):
        self.update_section("watcher", updates)

    def remember_unity_project(self, path: str):
        with self._lock:
            recent = [p for p in self.settings["engines"]["recent_unity_projects"] if p.lower() != path.lower()]
            self.settings["engines"]["recent_unity_projects"] = ([path] + recent)[:8]
            self.save()


settings_manager = SettingsManager()
