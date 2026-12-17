from conftest import make_topics
from pipeline.fake_llm import FakeLLM
from pipeline.llm import LLMBadOutput
from pipeline.models import Item, Profile, Settings
from pipeline.prompts import system_prompt, triage_payload
from pipeline.triage import select, triage

PROFILE = Profile(reader="an engineer", banned_phrases=["game-changer"], anti_interests=["crypto"])
IDS = ["ai", "robotics", "ee", "fusion-energy"]


def _items(n, prefix="i", hint=None):
    return [Item(id=f"{prefix}{k}", kind="paper", source="s", source_label="S", title=f"Title {prefix}{k}",
                 url=f"https://x.test/{prefix}{k}", published="2026-12-16T00:00:00+00:00",
                 summary="word " * 100, topic_hint=hint) for k in range(n)]


class StubLLM:
    triage_batch = 100
    card_batch = 5

    def __init__(self, replies):
        self.replies = list(replies)
        self.payloads = []

    def complete_json(self, system, payload):
        self.payloads.append(payload)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_system_prompt_mentions_topics_rules_and_banned_phrases():
    sp = system_prompt(PROFILE, make_topics())
    for needle in ["an engineer", "fusion-energy", "crypto", "game-changer", '"other"']:
        assert needle in sp


def test_triage_payload_is_compact():
    p = triage_payload(_items(1, hint="ee"), IDS)
    it = p["items"][0]
    assert p["task"] == "triage" and p["topics"] == IDS
    assert set(it) == {"id", "source", "title", "snippet", "hint"}
    assert len(it["snippet"]) <= 200 and it["hint"] == "ee"


def test_triage_chunks():
    fake = FakeLLM(triage_batch=3)
    scores = triage(_items(7), make_topics(), PROFILE, fake)
    assert len(fake.calls) == 3
    assert len(scores) == 7


def test_triage_ignores_unknown_ids_and_bad_topics():
    stub = StubLLM([{"scores": [
        {"id": "i0", "score": 14, "topic": "space"},
        {"id": "x", "score": 9, "topic": "ai"},
        {"id": "i1", "score": "nope", "topic": "ai"},
        "garbage",
    ]}])
    scores = triage(_items(2), make_topics(), PROFILE, stub)
    assert scores == {"i0": (10.0, "other")}


def test_triage_skips_bad_chunk_keeps_others():
    stub = StubLLM([LLMBadOutput("x"), {"scores": [{"id": "i3", "score": 7, "topic": "ee"}]}])
    stub.triage_batch = 3
    scores = triage(_items(6), make_topics(), PROFILE, stub)
    assert scores == {"i3": (7.0, "ee")}


def _scored(spec):
    """spec: list of (topic, score, count) -> (items, scores)"""
    items, scores = [], {}
    for topic, score, count in spec:
        for it in _items(count, prefix=f"{topic}-"):
            items.append(it)
            scores[it.id] = (score, topic)
    return items, scores


def _settings(budget):
    return Settings(per_run_max=budget, daily_target=70)


def _count(picks, topic):
    return sum(1 for _, _, t in picks if t == topic)


def test_select_floor():
    items, scores = _scored([("ai", 5.9, 5), ("ee", 6.0, 1)])
    picks = select(items, scores, IDS, _settings(10), 0)
    assert [p[0].id for p in picks] == ["ee-0"]


def test_select_topic_cap():
    items, scores = _scored([("ai", 9, 20), ("robotics", 7, 10), ("ee", 6.5, 10)])
    picks = select(items, scores, IDS, _settings(10), 0)
    assert len(picks) == 10
    assert _count(picks, "ai") == 4 and _count(picks, "robotics") == 4 and _count(picks, "ee") == 2


def test_select_fills_when_others_thin():
    items, scores = _scored([("ai", 9, 20), ("robotics", 7, 3)])
    picks = select(items, scores, IDS, _settings(10), 0)
    assert _count(picks, "robotics") == 3 and _count(picks, "ai") == 7


def test_select_min_per_topic():
    items, scores = _scored([("ai", 9, 30), ("fusion-energy", 6.5, 2)])
    picks = select(items, scores, IDS, _settings(10), 0)
    assert _count(picks, "fusion-energy") == 2


def test_select_daily_budget():
    items, scores = _scored([("ai", 9, 30), ("ee", 8, 30)])
    s = Settings(per_run_max=35, daily_target=70)
    assert len(select(items, scores, IDS, s, 60)) == 10
    assert select(items, scores, IDS, s, 80) == []


def test_select_sorted_by_score():
    items, scores = _scored([("ee", 7, 2), ("ai", 9, 2)])
    picks = select(items, scores, IDS, _settings(10), 0)
    assert [p[1] for p in picks] == sorted([p[1] for p in picks], reverse=True)
