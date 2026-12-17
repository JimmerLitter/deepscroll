"""Merge the same item seen in several sources, drop what was already seen."""
from __future__ import annotations

import copy

from .models import Item
from .textutil import norm_title


def _merge(a: Item, b: Item) -> Item:
    """Combine two Items with the same id. arXiv's own entry wins for identity and topic."""
    primary, other = (b, a) if b.source == "arxiv" and a.source != "arxiv" else (a, b)
    out = copy.deepcopy(primary)
    out.signals = {**other.signals, **primary.signals}
    out.image = primary.image or other.image
    if len(other.summary) > len(out.summary):
        out.summary = other.summary
    out.topic_hint = primary.topic_hint or other.topic_hint
    return out


def merge_and_filter(items: list[Item], seen: dict[str, str]) -> list[Item]:
    by_id: dict[str, Item] = {}
    for it in items:
        if it.id in seen:
            continue
        by_id[it.id] = _merge(by_id[it.id], it) if it.id in by_id else copy.deepcopy(it)
    out, titles = [], set()
    for it in by_id.values():
        key = norm_title(it.title)
        if key and key in titles:
            continue
        titles.add(key)
        out.append(it)
    return out
