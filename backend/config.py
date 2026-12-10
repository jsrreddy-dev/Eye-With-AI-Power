import copy
import json
import os
import threading
from pathlib import Path
from typing import Any, Dict

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = Path(os.environ.get("EYE_CONFIG_DIR", ROOT_DIR / "config"))
CONFIG_FILE = CONFIG_DIR / "providers.json"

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
    "ollama": {
        "name": "Ollama (local)",
        "type": "openai_compatible",
        "api_key": "",
        "base_url": "http://localhost:11434/v1",
        "model": "llama3.2:latest",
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
        "name": "Custom OpenAI-compatible",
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
