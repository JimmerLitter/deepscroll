"""Assemble the static site: the app plus data/*.json, ready for GitHub Pages."""
from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path

from .models import Config
from .state import State


def build_meta(cfg: Config, now: datetime, health: dict, llm_report: dict, counts: dict,
               note: str | None) -> dict:
    return {
        "version": 1,
        "generated_at": now.isoformat(),
        "topics": [{"id": t.id, "label": t.label, "color": t.color} for t in cfg.topics],
        "counts": dict(counts),
        "llm": llm_report,
        "sources": health,
        "note": note,
    }


def _dump(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def _build_id(app_dir: Path, stamp: str) -> str:
    h = hashlib.sha1(stamp.encode())
    for f in sorted(p for p in app_dir.rglob("*") if p.is_file() and "tests" not in p.relative_to(app_dir).parts):
        h.update(f.relative_to(app_dir).as_posix().encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:12]


def write_site(app_dir: Path, out_dir: Path, state: State, meta: dict) -> None:
    app_dir, out_dir = Path(app_dir).resolve(), Path(out_dir).resolve()
    if out_dir == app_dir or out_dir in app_dir.parents or out_dir == Path.cwd() or (out_dir / ".git").exists():
        raise ValueError(f"refusing to overwrite {out_dir}: pick an empty build directory")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    shutil.copytree(app_dir, out_dir, ignore=shutil.ignore_patterns("tests"))
    data = out_dir / "data"
    data.mkdir(parents=True, exist_ok=True)
    _dump(data / "fresh.json", state.fresh)
    _dump(data / "deepcuts.json", state.deepcuts)
    _dump(data / "seen.json", state.seen)
    _dump(data / "meta.json", meta)
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")
    sw = out_dir / "sw.js"
    if sw.exists():
        build = _build_id(app_dir, f"{meta.get('generated_at', '')}|{meta.get('published_at', '')}")
        sw.write_text(sw.read_text(encoding="utf-8").replace("__BUILD__", build), encoding="utf-8")
