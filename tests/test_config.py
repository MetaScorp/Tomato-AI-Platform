import os
import subprocess
import sys


def test_default_catalog_loads_without_overrides():
    env = {k: v for k, v in os.environ.items() if k not in ("PROVIDERS", "MODELS")}
    code = "from tomato import config; assert [m['provider'] for m in config.MODELS].count('groq') == 2"
    subprocess.run([sys.executable, "-c", code], env={**env, "GROQ_API_KEY": "x"}, check=True)
