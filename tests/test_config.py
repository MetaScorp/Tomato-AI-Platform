import os
import subprocess
import sys

import pytest


def test_default_catalog_loads_without_overrides():
    env = {k: v for k, v in os.environ.items() if k not in ("PROVIDERS", "MODELS")}
    code = "from tomato import config; assert [m['provider'] for m in config.MODELS].count('groq') == 2"
    subprocess.run([sys.executable, "-c", code], env={**env, "GROQ_API_KEY": "x"}, check=True)


@pytest.mark.parametrize("query", [
    "?sslmode=require&channel_binding=require",
    "?channel_binding=require&sslmode=require",
])
def test_channel_binding_is_removed_from_database_url(query):
    env = {**os.environ, "DATABASE_URL": f"postgresql://u:p@host/db{query}"}
    code = "from tomato import config; print(config.DATABASE_URL)"
    output = subprocess.check_output([sys.executable, "-c", code], env=env, text=True)
    assert output.strip() == "postgresql://u:p@host/db?sslmode=require"
