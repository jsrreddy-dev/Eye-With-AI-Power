import os
import sys
import tempfile
from pathlib import Path

# Settings must never touch the real config/providers.json, and real API keys in the environment must not leak in.
os.environ["EYE_CONFIG_DIR"] = tempfile.mkdtemp(prefix="eye-test-config-")
for var in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY", "NVIDIA_API_KEY"):
    os.environ.pop(var, None)

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
