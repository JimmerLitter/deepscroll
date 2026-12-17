"""Score candidates with the LLM, then pick a topic-balanced set within the daily budget."""
from __future__ import annotations

import math
from collections import Counter

from .llm import LLMBadOutput
from .models import Item, Profile, Settings, Topic
from .prompts import system_prompt, triage_payload


def triage(items: list[Item], topics: list[Topic], profile: Profile, llm) -> dict[str, tuple[float, str]]:
    """id -> (score 0-10, topic). Bad chunks are skipped; LLMExhausted propagates."""
    system = system_prompt(profile, topics)
    topic_ids = [t.id for t in topics]
    result: dict[str, tuple[float, str]] = {}
    i = 0
    while i < len(items):
        chunk = items[i: i + max(1, llm.triage_batch)]
        i += len(chunk)
        try:
            data = llm.complete_json(system, triage_payload(chunk, topic_ids))
        except LLMBadOutput:
            continue
        sent = {it.id for it in chunk}
        rows = data.get("scores") if isinstance(data.get("scores"), list) else []
        for row in rows:
            if not isinstance(row, dict) or row.get("id") not in sent or row.get("id") in result:
                continue
            try:
                score = min(10.0, max(0.0, float(row.get("score"))))
            except (TypeError, ValueError):
                continue
            topic = row.get("topic") if row.get("topic") in topic_ids else "other"
            result[row["id"]] = (score, topic)
    return result


def daily_budget(settings: Settings, added_last_24h: int) -> int:
    """How many new cards this run may add."""
    return max(0, min(settings.per_run_max, settings.daily_target - added_last_24h))


def select(items: list[Item], scores: dict[str, tuple[float, str]], topic_ids: list[str], settings: Settings,
           added_last_24h: int) -> list[tuple[Item, float, str]]:
    budget = daily_budget(settings, added_last_24h)
    if budget == 0:
        return []
    cands = sorted(
        ((it, *scores[it.id]) for it in items if it.id in scores and scores[it.id][0] >= settings.min_score),
        key=lambda c: (-c[1], c[0].id),
    )
    cap = math.ceil(settings.topic_cap * budget)
    picked: list[tuple[Item, float, str]] = []
    taken: set[str] = set()
    counts: Counter = Counter()

    def take(c):
        picked.append(c)
        taken.add(c[0].id)
        counts[c[2]] += 1

    # 1) every configured topic gets its best few
    for tid in topic_ids:
        for c in [c for c in cands if c[2] == tid][: settings.min_per_topic]:
            if len(picked) < budget:
                take(c)
    # 2) by score, no topic past the soft cap
    for c in cands:
        if len(picked) >= budget:
            break
        if c[0].id not in taken and counts[c[2]] < cap:
            take(c)
    # 3) anything left, by score
    for c in cands:
        if len(picked) >= budget:
            break
        if c[0].id not in taken:
            take(c)
    return sorted(picked, key=lambda c: (-c[1], c[0].id))
