"""Turn picked items into feed cards. Bad entries get one repair round, then are dropped individually."""
from __future__ import annotations

import re
from datetime import datetime

from .enrich import verify_holes
from .llm import LLMBadOutput, LLMExhausted
from .models import Item, Profile, Topic
from .prompts import cards_payload, holes_payload, system_prompt
from .textutil import trim_words

HOOK_MAX, WHY_MAX, DETAILS_MAX = 160, 260, 900
HOLE_TITLE_MAX, HOLE_HOOK_MAX, BODY_MAX = 120, 160, 1000
MAX_TAGS, MAX_HOLES, MIN_HOLES = 5, 3, 2


def _text(v) -> str:
    return re.sub(r"\s+", " ", v).strip() if isinstance(v, str) else ""


def clean_tags(raw) -> list[str]:
    out: list[str] = []
    for t in raw if isinstance(raw, list) else []:
        if not isinstance(t, str):
            continue
        t = re.sub(r"[^a-z0-9+.#]+", "-", t.strip().lower()).strip("-")
        if t and t not in out:
            out.append(t)
    return out[:MAX_TAGS]


def clean_holes(raw) -> list[dict]:
    holes = []
    for h in raw if isinstance(raw, list) else []:
        if not isinstance(h, dict):
            continue
        title, hook, body = _text(h.get("title")), _text(h.get("hook")), _text(h.get("body"))
        wiki, url = _text(h.get("wiki")) or None, _text(h.get("url")) or None
        if not (title and hook and body and (wiki or url)):
            continue
        holes.append({"title": trim_words(title, HOLE_TITLE_MAX), "hook": trim_words(hook, HOLE_HOOK_MAX),
                      "body": trim_words(body, BODY_MAX), "wiki": wiki, "url": url})
    return holes[:MAX_HOLES]


def banned_in(texts: list[str], banned: list[str]) -> list[str]:
    blob = " ".join(texts).lower()
    return [p for p in banned if p and p.lower() in blob]


def validate_card(raw: dict, item: Item, score: float, topic_ids: list[str], banned: list[str], *,
                  triage_topic: str | None = None, strict_holes: bool = True) -> tuple[dict | None, list[str]]:
    errors: list[str] = []
    hook, why, details = _text(raw.get("hook")), _text(raw.get("why")), _text(raw.get("details"))
    for name, value in (("hook", hook), ("why", why), ("details", details)):
        if not value:
            errors.append(f"missing {name}")
    for p in banned_in([hook, why, details], banned):
        errors.append(f"banned phrase: {p}")
    tags = clean_tags(raw.get("tags"))
    if not tags:
        errors.append("need 3-5 tags")
    holes = clean_holes(raw.get("rabbit_holes"))
    for h in list(holes):
        if banned_in([h["hook"], h["body"]], banned):
            holes.remove(h)
    if strict_holes and len(holes) < MIN_HOLES:
        errors.append("need 2-3 rabbit_holes, each with title, hook, body and a wiki title or url")
    if errors:
        return None, errors
    topic = raw.get("topic") if raw.get("topic") in topic_ids else (triage_topic or item.topic_hint or "other")
    return {
        "id": item.id, "kind": item.kind, "topic": topic, "source": item.source_label, "url": item.url,
        "title": item.title, "published": item.published, "added": None, "score": round(float(score), 2),
        "hook": trim_words(hook, HOOK_MAX), "why": trim_words(why, WHY_MAX),
        "details": trim_words(details, DETAILS_MAX), "tags": tags, "image": item.image, "rabbit_holes": holes,
    }, []


def write_cards(picks: list[tuple[Item, float, str]], topics: list[Topic], profile: Profile, llm,
                now: datetime) -> tuple[list[dict], bool]:
    """Returns (cards, exhausted). Cards come back in pick order."""
    system = system_prompt(profile, topics)
    topic_ids = [t.id for t in topics]
    done: dict[str, dict] = {}

    def run(batch, fix=None, strict=True) -> dict[str, list[str]]:
        data = llm.complete_json(system, cards_payload([(it, topic) for it, _, topic in batch], topic_ids, fix))
        replies: dict[str, dict] = {}
        for raw in data.get("cards") if isinstance(data.get("cards"), list) else []:
            if isinstance(raw, dict) and isinstance(raw.get("id"), str) and raw["id"] not in replies:
                replies[raw["id"]] = raw
        failed: dict[str, list[str]] = {}
        for it, score, topic in batch:
            raw = replies.get(it.id)
            if raw is None:
                failed[it.id] = ["missing from reply"]
                continue
            card, errs = validate_card(raw, it, score, topic_ids, profile.banned_phrases,
                                       triage_topic=topic, strict_holes=strict)
            if card is None:
                failed[it.id] = errs
            else:
                card["added"] = now.isoformat()
                done[it.id] = card
        return failed

    def batches(seq):
        i = 0
        while i < len(seq):
            chunk = seq[i: i + max(1, llm.card_batch)]
            i += len(chunk)
            yield chunk

    retry: dict[str, list[str]] = {}
    try:
        for batch in batches(list(picks)):
            try:
                retry.update(run(batch))
            except LLMBadOutput:
                continue
        by_id = {p[0].id: p for p in picks}
        again = [by_id[i] for i in retry]
        for batch in batches(again):
            try:
                run(batch, fix={it.id: retry[it.id] for it, _, _ in batch}, strict=False)
            except LLMBadOutput:
                continue
    except LLMExhausted:
        return [done[p[0].id] for p in picks if p[0].id in done], True
    return [done[p[0].id] for p in picks if p[0].id in done], False


def refill_holes(cards: list[dict], dropped: dict[str, list[str]], topics: list[Topic], profile: Profile, llm,
                 verifier) -> tuple[int, bool]:
    """Cards left with fewer than MIN_HOLES verified rabbit holes ask the model once more, avoiding the titles that
    failed. New holes are verified and appended up to MAX_HOLES. Returns (holes added, exhausted)."""
    thin = [c for c in cards if len(c["rabbit_holes"]) < MIN_HOLES]
    system = system_prompt(profile, topics)
    step = max(1, llm.card_batch)
    added = 0
    for i in range(0, len(thin), step):
        batch = thin[i: i + step]
        try:
            data = llm.complete_json(system, holes_payload(batch, dropped))
        except LLMBadOutput:
            continue
        except LLMExhausted:
            return added, True
        replies = {r["id"]: r for r in (data.get("cards") if isinstance(data.get("cards"), list) else [])
                   if isinstance(r, dict) and isinstance(r.get("id"), str)}
        new = {c["id"]: [h for h in clean_holes((replies.get(c["id"]) or {}).get("rabbit_holes"))
                         if not banned_in([h["hook"], h["body"]], profile.banned_phrases)] for c in batch}
        verifier.prefetch([h["wiki"] for holes in new.values() for h in holes if h.get("wiki")])
        for card in batch:
            have = {h["url"] for h in card["rabbit_holes"]}
            for h in verify_holes(new[card["id"]], verifier):
                if len(card["rabbit_holes"]) >= MAX_HOLES:
                    break
                if h["url"] not in have:
                    have.add(h["url"])
                    card["rabbit_holes"].append(h)
                    added += 1
    return added, False
