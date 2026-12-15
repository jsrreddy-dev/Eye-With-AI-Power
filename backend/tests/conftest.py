import os
import sys
import tempfile
from pathlib import Path

# Settings must never touch the real config/providers.json, and real API keys in the environment must not leak in.
os.environ["EYE_CONFIG_DIR"] = tempfile.mkdtemp(prefix="eye-test-config-")
for var in [v for v in os.environ if v.endswith("_API_KEY") or v == "HF_TOKEN"]:
    del os.environ[var]

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
