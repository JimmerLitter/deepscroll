"""Prompt text. The system prompt carries the reader profile; each payload carries one task as JSON."""
from __future__ import annotations

from .models import Item, Profile, Topic


def system_prompt(profile: Profile, topics: list[Topic]) -> str:
    topic_lines = "\n".join(f"- {t.id} ({t.label}): {t.interests}" for t in topics)
    lines = [
        "You curate and write a personal feed of frontier science and engineering for one reader.",
        "It replaces doomscrolling, so every card must be worth stopping for and must teach something real.",
        "",
        f"READER: {profile.reader}",
    ]
    if profile.interests_note:
        lines.append(f"WHAT THEY WANT: {profile.interests_note}")
    lines += [
        "",
        'TOPICS (use these ids exactly; use "other" when nothing fits):',
        topic_lines,
    ]
    if profile.anti_interests:
        lines += ["", "NOT INTERESTED IN:"] + [f"- {a}" for a in profile.anti_interests]
    if profile.tone:
        lines += ["", f"TONE: {profile.tone}"]
    if profile.banned_phrases:
        lines += ["", "NEVER USE THESE PHRASES: " + ", ".join(f'"{p}"' for p in profile.banned_phrases)]
    if profile.good_hooks:
        lines += ["", "GOOD HOOKS (style examples only, not facts):"] + [f"- {h}" for h in profile.good_hooks]
    if profile.bad_hooks:
        lines += ["", "BAD HOOKS (never write like this):"] + [f"- {h}" for h in profile.bad_hooks]
    lines += [
        "",
        "RULES:",
        "- State only facts that appear in the provided source text. Never invent numbers, names, or results.",
        "- Background and explainers may use well-established textbook knowledge only.",
        "- Every background card must point to a real source, preferably the exact title of an English Wikipedia "
        "article. Use an arxiv.org/abs URL only for a classic paper whose ID you are certain of. If unsure a source "
        "exists, pick another.",
        "- The user message is a JSON task. Reply with one JSON object in exactly the requested output format.",
    ]
    return "\n".join(lines)


# Wikipedia first: titles are checked in one batch, and in a real run 3 of 4 DOIs from the model did not exist.
SOURCE_FIELD = ("wiki (the exact title of an English Wikipedia article); only when no article covers it, url (the "
                "arxiv.org/abs/... link of a classic paper whose ID you are certain of) instead")

TRIAGE_INSTRUCTIONS = (
    "Score every item 0-10 for how much this reader would want it in today's feed. "
    "9-10: a major result or genuinely new capability with real technical substance. "
    "7-8: solid, specific, and interesting to an engineer in these topics. "
    "5-6: incremental, narrow, or thin on substance. "
    "0-4: off-topic, hype, business-only, or a NOT INTERESTED item. "
    "Give each item the single best topic id ('hint' is the source's guess and may be wrong). "
    "Return one entry per item id."
)

CARDS_INSTRUCTIONS = (
    "Write one feed card per item. "
    "hook: at most 120 characters; what is new and how big, concrete, with numbers from the source when it has "
    "them; do not just restate the title. "
    "why: at most 220 characters; why it matters: what it unlocks or how it compares with the previous state of "
    "the art. "
    "details: at most 100 words; what they did and how, plainly, for an engineer. "
    "topic: one topic id. "
    "tags: 3-5 short lowercase tags naming specific concepts (for example 'gan', 'diffusion-policy', 'hts-magnet'). "
    "rabbit_holes: exactly 3 deeper cards on the fundamentals or classic work behind this item, each with title "
    "(the concept or classic paper), hook (at most 100 characters), body (at most 120 words, a crisp explainer), "
    f"and {SOURCE_FIELD}. "
    "If 'fix' lists problems for an id, correct them."
)

DEEPCUTS_INSTRUCTIONS = (
    "Write n evergreen 'deep cut' cards: fundamentals, landmark papers, and key ideas an engineer in these topics "
    "should know. Spread them across the topics, leaning toward 'hot' topics (counts of today's picks). "
    "Never repeat anything listed in 'covered'. Each card: topic (a topic id), title, hook (at most 100 "
    "characters), body (at most 120 words, a crisp explainer with the core idea and why it matters), tags (2-5 "
    f"lowercase), and {SOURCE_FIELD}."
)

HOLES_INSTRUCTIONS = (
    "These cards lost rabbit holes because their sources could not be found. For each card write 3 new rabbit "
    "holes on the fundamentals or classic work behind it, each with title (the concept), hook (at most 100 "
    "characters), body (at most 120 words, a crisp explainer) and wiki (the exact title of an English Wikipedia "
    "article you are sure exists). Never reuse anything in the card's 'avoid' list."
)


def triage_payload(items: list[Item], topic_ids: list[str]) -> dict:
    return {
        "task": "triage",
        "instructions": TRIAGE_INSTRUCTIONS,
        "topics": list(topic_ids),
        "items": [
            {"id": it.id, "source": it.source_label, "title": it.title, "snippet": it.summary[:200],
             "hint": it.topic_hint}
            for it in items
        ],
        "output": {"scores": [{"id": "<item id>", "score": 7.5, "topic": "<topic id>"}]},
    }


def cards_payload(entries: list[tuple[Item, str]], topic_ids: list[str], fix: dict | None = None) -> dict:
    payload = {
        "task": "cards",
        "instructions": CARDS_INSTRUCTIONS,
        "topics": list(topic_ids),
        "items": [
            {"id": it.id, "topic": topic, "source": it.source_label, "title": it.title, "summary": it.summary}
            for it, topic in entries
        ],
        "output": {"cards": [{
            "id": "<item id>", "hook": "...", "why": "...", "details": "...", "topic": "<topic id>",
            "tags": ["..."],
            "rabbit_holes": [{"title": "...", "hook": "...", "body": "...", "wiki": "<exact Wikipedia title>"},
                             {"title": "...", "hook": "...", "body": "...", "wiki": "<exact Wikipedia title>"},
                             {"title": "...", "hook": "...", "body": "...", "wiki": "<exact Wikipedia title>"}],
        }]},
    }
    if fix:
        payload["fix"] = fix
    return payload


def deepcuts_payload(n: int, topic_ids: list[str], hot: dict[str, int], covered: list[str]) -> dict:
    return {
        "task": "deepcuts",
        "instructions": DEEPCUTS_INSTRUCTIONS,
        "n": n,
        "topics": list(topic_ids),
        "hot": dict(hot),
        "covered": list(covered),
        "output": {"cards": [{"topic": "<topic id>", "title": "...", "hook": "...", "body": "...",
                              "tags": ["..."], "wiki": "<exact Wikipedia title>"}]},
    }


def holes_payload(cards: list[dict], dropped: dict[str, list[str]]) -> dict:
    return {
        "task": "rabbit_holes",
        "instructions": HOLES_INSTRUCTIONS,
        "cards": [{"id": c["id"], "title": c["title"], "hook": c["hook"],
                   "avoid": [h["title"] for h in c["rabbit_holes"]] + list(dropped.get(c["id"], []))}
                  for c in cards],
        "output": {"cards": [{"id": "<card id>", "rabbit_holes": [
            {"title": "...", "hook": "...", "body": "...", "wiki": "<exact Wikipedia title>"}]}]},
    }
