import os
import json
from pathlib import Path
from typing import Dict, Any, Optional

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
CONFIG_FILE = CONFIG_DIR / "providers.json"

DEFAULT_PROVIDERS = {
    "opencode": {
        "name": "OpenCode Zen / Free Tier",
        "type": "opencode",
        "api_key": "",
        "base_url": "https://opencode-zen.example/v1",
        "model": "zen-free-orchestrator",
        "enabled": True,
        "is_local": False
    },
    "nvidia_nim": {
        "name": "NVIDIA NIM (Nemotron)",
        "type": "openai_compatible",
        "api_key": os.getenv("NVIDIA_API_KEY", ""),
        "base_url": "https://integrate.api.nvidia.com/v1",
        "model": "nvidia/nemotron-4-340b-instruct",
        "enabled": True,
        "is_local": False
    },
    "gemini": {
        "name": "Google Gemini",
        "type": "gemini",
        "api_key": os.getenv("GEMINI_API_KEY", ""),
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "model": "gemini-2.5-flash",
        "enabled": True,
        "is_local": False
    },
    "ollama": {
        "name": "Meta Llama / Local (Ollama)",
        "type": "openai_compatible",
        "api_key": "ollama",
        "base_url": "http://localhost:11434/v1",
        "model": "llama3.2:latest",
        "enabled": True,
        "is_local": True
    },
    "openai": {
        "name": "OpenAI (GPT-4o)",
        "type": "openai_compatible",
        "api_key": os.getenv("OPENAI_API_KEY", ""),
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o",
        "enabled": True,
        "is_local": False
    },
    "anthropic": {
        "name": "Anthropic (Claude)",
        "type": "anthropic",
        "api_key": os.getenv("ANTHROPIC_API_KEY", ""),
        "base_url": "https://api.anthropic.com/v1",
        "model": "claude-3-7-sonnet-20250219",
        "enabled": True,
        "is_local": False
    }
}

class SettingsManager:
    def __init__(self):
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        self.settings = self._load()

    def _load(self) -> Dict[str, Any]:
        if CONFIG_FILE.exists():
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    # Merge defaults
                    providers = DEFAULT_PROVIDERS.copy()
                    if "providers" in data:
                        for k, v in data["providers"].items():
                            if k in providers:
                                providers[k].update(v)
                            else:
                                providers[k] = v
                    return {
                        "active_provider": data.get("active_provider", "gemini"),
                        "providers": providers,
                        "watcher": data.get("watcher", {
                            "fps": 1.5,
                            "diff_threshold": 4.0,
                            "console_red_alert": True,
                            "play_mode_detection": True
                        })
                    }
            except Exception:
                pass
        return {
            "active_provider": "gemini",
            "providers": DEFAULT_PROVIDERS,
            "watcher": {
                "fps": 1.5,
                "diff_threshold": 4.0,
                "console_red_alert": True,
                "play_mode_detection": True
            }
        }

    def save(self):
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(self.settings, f, indent=2)

    def get_public_settings(self) -> Dict[str, Any]:
        """Returns settings with masked API keys for frontend display."""
        safe_providers = {}
        for p_id, p_data in self.settings["providers"].items():
            key = p_data.get("api_key", "")
            masked = f"{key[:4]}...{key[-4:]}" if len(key) > 8 else ("****" if key else "")
            safe_providers[p_id] = {
                **p_data,
                "api_key_masked": masked,
                "has_key": bool(key)
            }
        return {
            "active_provider": self.settings.get("active_provider", "gemini"),
            "providers": safe_providers,
            "watcher": self.settings.get("watcher", {})
        }

    def update_provider(self, provider_id: str, updates: Dict[str, Any]):
        if provider_id not in self.settings["providers"]:
            self.settings["providers"][provider_id] = {}
        
        # Don't overwrite key if masked string is provided back
        if "api_key" in updates and "..." in updates["api_key"]:
            del updates["api_key"]

        self.settings["providers"][provider_id].update(updates)
        self.save()

    def set_active_provider(self, provider_id: str):
        if provider_id in self.settings["providers"]:
            self.settings["active_provider"] = provider_id
            self.save()

    def set_provider_model(self, provider_id: str, model_name: str):
        if provider_id in self.settings["providers"]:
            self.settings["providers"][provider_id]["model"] = model_name
            self.save()

    def update_watcher_settings(self, updates: Dict[str, Any]):
        self.settings["watcher"].update(updates)
        self.save()

settings_manager = SettingsManager()
