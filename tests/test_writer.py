import re

from conftest import FIXTURE_NOW, StubLLM, make_topics
from pipeline.fake_llm import FakeLLM
from pipeline.llm import LLMBadOutput, LLMExhausted
from pipeline.models import Item, Profile
from pipeline.writer import refill_holes, validate_card, write_cards

PROFILE = Profile(reader="an engineer", banned_phrases=["game-changer", "groundbreaking"])
IDS = ["ai", "robotics", "ee", "fusion-energy"]
CARD_KEYS = {"id", "kind", "topic", "source", "url", "title", "published", "added", "score", "hook", "why",
             "details", "tags", "image", "rabbit_holes"}


def _pick(i, topic="ee", score=8.0):
    it = Item(id=f"p{i}", kind="paper", source="arxiv", source_label="arXiv", title=f"Paper {i}",
              url=f"https://arxiv.org/abs/2612.0000{i}", published="2026-12-16T00:00:00+00:00",
              summary="An abstract.", image=None, topic_hint=topic)
    return (it, score, topic)


def _hole(title="Buck converter", **kw):
    h = {"title": title, "hook": "How it steps voltage down", "body": "Switch, inductor, diode.", "wiki": title}
    h.update(kw)
    return h


def _raw(id, hook="A concrete hook", **kw):
    r = {"id": id, "hook": hook, "why": "Because it matters.", "details": "What they did.", "topic": "ee",
         "tags": ["gan", "power"], "rabbit_holes": [_hole(), _hole("MOSFET")]}
    r.update(kw)
    return r


def test_cards_built_with_all_fields():
    fake = FakeLLM(card_batch=2)
    cards, exhausted = write_cards([_pick(i) for i in range(5)], make_topics(), PROFILE, fake, FIXTURE_NOW)
    assert exhausted is False
    assert len(fake.calls) == 3 and len(cards) == 5
    for c in cards:
        assert set(c) == CARD_KEYS
        assert 3 <= len(c["tags"]) <= 5
        assert 2 <= len(c["rabbit_holes"]) <= 3
        assert c["added"] == FIXTURE_NOW.isoformat() and c["source"] == "arXiv"


def test_long_fields_trimmed():
    card, errors = validate_card(_raw("p1", hook="x" * 50 + " " + "y" * 150), _pick(1)[0], 8.0, IDS, ["game-changer"])
    assert errors == []
    assert len(card["hook"]) <= 160 and card["hook"].endswith("…")


def test_banned_phrase_retried_then_dropped():
    stub = StubLLM([
        {"cards": [_raw("p1", hook="A game-changer for chargers"), _raw("p2")]},
        {"cards": [_raw("p1", hook="Still a Game-Changer")]},
    ])
    stub.card_batch = 5
    cards, _ = write_cards([_pick(1), _pick(2)], make_topics(), PROFILE, stub, FIXTURE_NOW)
    assert [c["id"] for c in cards] == ["p2"]
    assert "p1" in stub.payloads[1]["fix"]
    assert [i["id"] for i in stub.payloads[1]["items"]] == ["p1"]


def test_unknown_duplicate_missing_ids():
    stub = StubLLM([
        {"cards": [_raw("zzz"), _raw("p1", hook="first"), _raw("p1", hook="second")]},
        {"cards": []},
    ])
    stub.card_batch = 5
    cards, _ = write_cards([_pick(1), _pick(2)], make_topics(), PROFILE, stub, FIXTURE_NOW)
    assert [(c["id"], c["hook"]) for c in cards] == [("p1", "first")]
    assert stub.payloads[1]["fix"] == {"p2": ["missing from reply"]}


def test_bad_output_drops_only_that_batch():
    stub = StubLLM([LLMBadOutput("x"), {"cards": [_raw("p2")]}])
    stub.card_batch = 1
    cards, exhausted = write_cards([_pick(1), _pick(2)], make_topics(), PROFILE, stub, FIXTURE_NOW)
    assert [c["id"] for c in cards] == ["p2"] and exhausted is False


def test_exhausted_returns_partial():
    stub = StubLLM([{"cards": [_raw("p1")]}, LLMExhausted("x")])
    stub.card_batch = 1
    cards, exhausted = write_cards([_pick(1), _pick(2)], make_topics(), PROFILE, stub, FIXTURE_NOW)
    assert [c["id"] for c in cards] == ["p1"] and exhausted is True


def test_hole_without_link_dropped_and_capped():
    holes = [_hole("A"), _hole("B", wiki=None), _hole("C"), _hole("D", wiki=None, url="https://arxiv.org/abs/1706.03762"),
             _hole("E")]
    card, errors = validate_card(_raw("p1", rabbit_holes=holes), _pick(1)[0], 8.0, IDS, [])
    assert [h["title"] for h in card["rabbit_holes"]] == ["A", "C", "D"]


def test_too_few_holes_is_an_error_unless_lenient():
    raw = _raw("p1", rabbit_holes=[_hole("A")])
    card, errors = validate_card(raw, _pick(1)[0], 8.0, IDS, [])
    assert card is None and errors
    card, errors = validate_card(raw, _pick(1)[0], 8.0, IDS, [], strict_holes=False)
    assert card is not None and len(card["rabbit_holes"]) == 1


def test_bad_topic_falls_back_to_triage_topic_and_tags_cleaned():
    raw = _raw("p1", topic="space", tags=["GaN", "gan", " Power Electronics ", "", 7, "a", "b", "c", "d"])
    card, _ = validate_card(raw, _pick(1, topic="ee")[0], 8.0, IDS, [], triage_topic="ee")
    assert card["topic"] == "ee"
    assert card["tags"] == ["gan", "power-electronics", "a", "b", "c"]


def test_card_request_asks_for_three_rabbit_holes():
    # The model writes the fewest holes it is allowed (2 every time in a real run), so one failed link left a
    # card with a single hole. Asked for 3, a card keeps 2 when one fails the link check.
    from pipeline.prompts import cards_payload
    payload = cards_payload([(_pick(1)[0], "ai")], IDS)
    assert "rabbit_holes: exactly 3 " in payload["instructions"]
    assert len(payload["output"]["cards"][0]["rabbit_holes"]) == 3


def test_sources_are_wikipedia_articles_not_dois():
    # In a real run 3 of the 4 DOIs spot-checked did not exist, and the example nudged one hole in 3 to a paper link.
    from pipeline.prompts import CARDS_INSTRUCTIONS, DEEPCUTS_INSTRUCTIONS, cards_payload, system_prompt
    for text in (CARDS_INSTRUCTIONS, DEEPCUTS_INSTRUCTIONS, system_prompt(PROFILE, make_topics())):
        assert not re.search(r"\bdoi\b", text.lower())
    holes = cards_payload([(_pick(1)[0], "ai")], IDS)["output"]["cards"][0]["rabbit_holes"]
    assert all("wiki" in h and "url" not in h for h in holes)


class KnownTitles:
    """A Verifier stand-in that knows these Wikipedia titles."""

    def __init__(self, titles):
        self.titles = set(titles)

    def prefetch(self, titles):
        pass

    def wiki(self, title):
        if title not in self.titles:
            return None
        return {"url": "https://en.wikipedia.org/wiki/" + title.replace(" ", "_"), "image": None, "source": "Wikipedia"}

    def paper(self, url, title):
        return None


def _card(id, holes):
    return {"id": id, "title": f"Paper {id}", "hook": "A hook", "rabbit_holes": [
        {"title": t, "hook": "h", "body": "b", "url": "https://en.wikipedia.org/wiki/" + t.replace(" ", "_"),
         "image": None, "source": "Wikipedia"} for t in holes]}


def test_refill_tops_up_only_thin_cards_with_new_verified_holes():
    p1, p2, p3 = _card("p1", ["Buck converter"]), _card("p2", ["MOSFET", "FinFET"]), _card("p3", ["Silicon carbide"])
    stub = StubLLM([{"cards": [
        {"id": "p1", "rabbit_holes": [_hole("Buck converter"), _hole("Made up"), _hole("MOSFET")]},
        {"id": "p3", "rabbit_holes": [_hole("FinFET"), _hole("Gallium nitride"), _hole("Tokamak")]},
    ]}])
    known = KnownTitles({"Buck converter", "MOSFET", "FinFET", "Gallium nitride", "Tokamak", "Silicon carbide"})
    added, exhausted = refill_holes([p1, p2, p3], {"p1": ["Stellarator symmetry"]}, make_topics(), PROFILE, stub, known)
    assert (added, exhausted) == (3, False)
    assert [h["title"] for h in p1["rabbit_holes"]] == ["Buck converter", "MOSFET"]  # duplicate and made-up skipped
    assert [h["title"] for h in p3["rabbit_holes"]] == ["Silicon carbide", "FinFET", "Gallium nitride"]  # capped at 3
    assert [c["id"] for c in stub.payloads[0]["cards"]] == ["p1", "p3"]  # p2 already has 2
    assert stub.payloads[0]["cards"][0]["avoid"] == ["Buck converter", "Stellarator symmetry"]


def test_refill_keeps_cards_as_they_are_when_quota_runs_out():
    p1 = _card("p1", ["Buck converter"])
    added, exhausted = refill_holes([p1], {}, make_topics(), PROFILE, StubLLM([LLMExhausted("x")]), KnownTitles(set()))
    assert (added, exhausted) == (0, True) and len(p1["rabbit_holes"]) == 1
