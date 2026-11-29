"""Seed the data directory on first boot.

A free host (a Hugging Face Space, a Render free service) loses its disk on every restart, so the demo run would
vanish. The image carries a snapshot of the demo state under demo/seed/ (made by `python demo/make_seed.py` from
data/): the runs database, the LangGraph checkpoints the QA gate resumes from, and the embedded Qdrant policy
index. At startup they are copied into the data directory when it holds no runs database yet. A data directory
that already has secondline.sqlite is never touched, so local runs and real volumes keep their data. Set
SECONDLINE_SEED_DIR to another folder, or to an empty string to disable.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from .config import ROOT

DEFAULT_SEED_DIR = ROOT / "demo" / "seed"
SEED_FILES = ("secondline.sqlite", "checkpoints.sqlite")
SEED_DIRS = ("qdrant",)  # optional: without it the index is rebuilt on the first review (needs the embedding models)


def seed_data_dir(data_dir: Path, seed_dir: Path | None = None) -> list[str]:
    """Copy the seed into data_dir when it has no runs database. Returns the names copied (empty if nothing was)."""
    if seed_dir is None:
        env = os.environ.get("SECONDLINE_SEED_DIR")
        if env is not None and not env.strip():
            return []
        seed_dir = Path(env) if env else DEFAULT_SEED_DIR
    if (data_dir / SEED_FILES[0]).exists() or not (seed_dir / SEED_FILES[0]).exists():
        return []
    data_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for name in SEED_FILES:
        src = seed_dir / name
        if src.is_file():
            shutil.copyfile(src, data_dir / name)
            copied.append(name)
    for name in SEED_DIRS:
        src = seed_dir / name
        if src.is_dir() and not (data_dir / name).exists():
            shutil.copytree(src, data_dir / name, ignore=shutil.ignore_patterns(".lock"))
            copied.append(name + "/")
    return copied
