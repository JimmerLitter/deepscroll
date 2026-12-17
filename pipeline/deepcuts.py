"""Evergreen deep-cut cards: fundamentals and landmark work, each tied to a verified source."""
from __future__ import annotations

import hashlib
from datetime import datetime

from .enrich import verify_holes
from .llm import LLMBadOutput, LLMExhausted
from .models import Profile, Topic
from .prompts import deepcuts_payload, system_prompt
from .textutil import norm_title
from .writer import clean_tags, banned_in, clean_holes

CHUNK = 20
COVERED_MAX = 400


def make_deep_cuts(n: int, topics: list[Topic], hot: dict[str, int], library: list[dict], profile: Profile, llm,
                   verifier, now: datetime) -> list[dict]:
    system = system_prompt(profile, topics)
    topic_ids = [t.id for t in topics]
    covered = [c.get("title", "") for c in library[:COVERED_MAX] if c.get("title")]
    known = {norm_title(c["title"]) for c in library if isinstance(c.get("title"), str)}  # whole library
    made: list[dict] = []
    remaining = n
    while remaining > 0:
        k = min(CHUNK, remaining)
        remaining -= k
        payload = deepcuts_payload(k, topic_ids, hot, covered + [c["title"] for c in made])
        try:
            data = llm.complete_json(system, payload)
        except LLMBadOutput:
            continue
        except LLMExhausted:
            break
        raws = data.get("cards") if isinstance(data.get("cards"), list) else []
        verifier.prefetch([r["wiki"] for r in raws if isinstance(r, dict) and isinstance(r.get("wiki"), str)])
        for raw in raws:
            if not isinstance(raw, dict) or raw.get("topic") not in topic_ids:
                continue
            holes = clean_holes([raw])  # same shape rules as a rabbit hole: title, hook, body, wiki|url
            if not holes or banned_in([holes[0]["hook"], holes[0]["body"]], profile.banned_phrases):
                continue
            key = norm_title(holes[0]["title"])
            if not key or key in known:
                continue
            verified = verify_holes(holes, verifier)
            if not verified:
                continue
            v = verified[0]
            known.add(key)
            made.append({
                "id": "dc:" + hashlib.sha1(key.encode()).hexdigest()[:12], "kind": "deepcut", "topic": raw["topic"],
                "title": v["title"], "hook": v["hook"], "body": v["body"],
                "tags": clean_tags(raw.get("tags")) or [raw["topic"]],
                "url": v["url"], "image": v.get("image"), "source": v["source"], "added": now.isoformat(),
            })
    return made
