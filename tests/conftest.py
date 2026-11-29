"""Offline test setup: hash embedder, mock provider, throwaway data dir. Env must be set before any secondline import."""

import os
import tempfile

os.environ.setdefault("SECONDLINE_EMBEDDER", "hash")
os.environ.setdefault("LLM_PROVIDER", "mock")
os.environ.setdefault("SECONDLINE_DATA_DIR", tempfile.mkdtemp(prefix="secondline-test-"))

import json  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

from secondline.tools import default_context  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def ctx():
    return default_context(in_memory_index=True)


@pytest.fixture(scope="session")
def truth():
    return {t["alert_id"]: t for t in json.loads((ROOT / "demo" / "truth.json").read_text())}
