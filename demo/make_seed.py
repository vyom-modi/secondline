"""Snapshot the local demo state into demo/seed/ so a hosted copy boots with the same run.

Run from the repo root (the server may stay up; SQLite's online backup folds any WAL into the copy):

    .venv/bin/python demo/make_seed.py

Copies data/secondline.sqlite (runs, reviews, events, calls), data/checkpoints.sqlite (the LangGraph checkpoint
the QA gate resumes from when the run is signed) and data/qdrant/ (the embedded policy index, so the hosted copy
does not rebuild it). Commit demo/seed/ afterwards; the image copies it in, and secondline/seed.py restores it on
the first boot of an empty data directory.
"""

from __future__ import annotations

import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data"
DST = ROOT / "demo" / "seed"
FILES = ("secondline.sqlite", "checkpoints.sqlite")


def snapshot(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    with sqlite3.connect(f"file:{src}?mode=ro", uri=True) as s, sqlite3.connect(dst) as d:
        s.backup(d)
        d.execute("pragma journal_mode=delete")  # one plain file; the store switches to WAL itself after copying


def main() -> int:
    DST.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        src = SRC / name
        if not src.exists():
            print(f"skip {name}: not found in {SRC}")
            continue
        snapshot(src, DST / name)
        print(f"wrote {DST / name} ({(DST / name).stat().st_size // 1024} KB)")
    qsrc, qdst = SRC / "qdrant", DST / "qdrant"
    if qsrc.is_dir():
        if qdst.exists():
            shutil.rmtree(qdst)
        for p in qsrc.rglob("*"):
            if p.name == ".lock" or p.is_dir():
                continue
            out = qdst / p.relative_to(qsrc)
            if p.suffix == ".sqlite":
                snapshot(p, out)
            else:
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, out)
        print(f"wrote {qdst}/ ({sum(f.stat().st_size for f in qdst.rglob('*') if f.is_file()) // 1024} KB)")
    runs = DST / FILES[0]
    if runs.exists():
        with sqlite3.connect(f"file:{runs}?mode=ro", uri=True) as c:
            for rid, status in c.execute("select id, status from runs order by created_at"):
                n = c.execute("select count(*) from reviews where run_id=?", (rid,)).fetchone()[0]
                print(f"  run {rid}  {status:<12} {n} reviews")
    return 0


if __name__ == "__main__":
    sys.exit(main())
