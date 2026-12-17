"""Pipeline state: what was seen, the fresh-card window, the deep-cut library. Stored as JSON."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import Settings

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


@dataclass
class State:
    seen: dict[str, str] = field(default_factory=dict)
    fresh: list[dict] = field(default_factory=list)
    deepcuts: list[dict] = field(default_factory=list)


def parse_dt(s) -> datetime:
    try:
        dt = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return _EPOCH
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def read_json(path: Path, kind: type, default):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return data if isinstance(data, kind) else default


def _cards(data: list) -> list[dict]:
    return [c for c in data if isinstance(c, dict) and isinstance(c.get("id"), str)]


def load_state(data_dir: Path) -> State:
    d = Path(data_dir)
    seen = {k: v for k, v in read_json(d / "seen.json", dict, {}).items() if isinstance(v, str)}
    return State(seen=seen, fresh=_cards(read_json(d / "fresh.json", list, [])),
                 deepcuts=_cards(read_json(d / "deepcuts.json", list, [])))


def prune(state: State, now: datetime, settings: Settings) -> State:
    fresh_cut = now - timedelta(days=settings.fresh_days)
    seen_cut = now - timedelta(days=settings.seen_days)
    deep = sorted(state.deepcuts, key=lambda c: parse_dt(c.get("added")), reverse=True)
    return State(
        seen={k: v for k, v in state.seen.items() if parse_dt(v) >= seen_cut},
        fresh=[c for c in state.fresh if parse_dt(c.get("added")) >= fresh_cut],
        deepcuts=deep[: settings.deepcuts_cap],
    )


def added_last_24h(state: State, now: datetime) -> int:
    cut = now - timedelta(hours=24)
    return sum(1 for c in state.fresh if parse_dt(c.get("added")) >= cut)
