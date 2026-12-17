from conftest import FIXTURE_NOW, StubLLM, make_topics
from pipeline.deepcuts import make_deep_cuts
from pipeline.fake_llm import FakeLLM
from pipeline.llm import LLMExhausted
from pipeline.models import Profile

PROFILE = Profile(reader="an engineer", banned_phrases=["groundbreaking"])


class StubVerifier:
    def __init__(self, reject=()):
        self.reject = set(reject)
        self.prefetched = []

    def prefetch(self, titles):
        self.prefetched.append(list(titles))

    def wiki(self, title):
        if title in self.reject:
            return None
        return {"url": "https://en.wikipedia.org/wiki/" + title.replace(" ", "_"), "image": None, "source": "Wikipedia"}

    def paper(self, url, title):
        return None


def _raw(title, topic="fusion-energy", **kw):
    r = {"topic": topic, "title": title, "hook": f"Why {title} matters", "body": f"{title} explained.",
         "tags": ["fundamentals"], "wiki": title}
    r.update(kw)
    return r


def test_seed_chunks_of_20():
    fake = FakeLLM()
    out = make_deep_cuts(40, make_topics(), {}, [], PROFILE, fake, StubVerifier(), FIXTURE_NOW)
    assert [c["n"] for c in fake.calls] == [20, 20]
    assert len(out) == 40 and len({c["title"] for c in out}) == 40


def test_payload_has_covered_and_hot():
    stub = StubLLM([{"cards": []}])
    library = [{"title": "Tokamak"}, {"title": "Stellarator"}]
    make_deep_cuts(5, make_topics(), {"ee": 3}, library, PROFILE, stub, StubVerifier(), FIXTURE_NOW)
    p = stub.payloads[0]
    assert p["task"] == "deepcuts" and p["n"] == 5 and p["hot"] == {"ee": 3}
    assert {"Tokamak", "Stellarator"} <= set(p["covered"])


def test_dedupes_against_library_and_itself():
    stub = StubLLM([{"cards": [_raw("Tokamak"), _raw("Stellarator"), _raw("stellarator!")]}])
    out = make_deep_cuts(3, make_topics(), {}, [{"title": "tokamak"}], PROFILE, stub, StubVerifier(), FIXTURE_NOW)
    assert [c["title"] for c in out] == ["Stellarator"]


def test_unverified_bad_topic_and_banned_dropped_and_shape():
    stub = StubLLM([{"cards": [
        _raw("Divertor"),
        _raw("Made-up thing"),
        _raw("Buck converter", topic="space"),
        _raw("Lawson criterion", hook="A groundbreaking idea"),
        _raw("No link", wiki=None),
    ]}])
    out = make_deep_cuts(5, make_topics(), {}, [], PROFILE, stub, StubVerifier(reject={"Made-up thing"}), FIXTURE_NOW)
    assert [c["title"] for c in out] == ["Divertor"]
    c = out[0]
    assert c["kind"] == "deepcut" and c["topic"] == "fusion-energy" and c["id"].startswith("dc:")
    assert c["url"] == "https://en.wikipedia.org/wiki/Divertor" and c["source"] == "Wikipedia"
    assert c["added"] == FIXTURE_NOW.isoformat()
    assert set(c) == {"id", "kind", "topic", "title", "hook", "body", "tags", "url", "image", "source", "added"}


def test_exhausted_returns_partial():
    stub = StubLLM([{"cards": [_raw("Divertor")]}, LLMExhausted("x")])
    out = make_deep_cuts(40, make_topics(), {}, [], PROFILE, stub, StubVerifier(), FIXTURE_NOW)
    assert [c["title"] for c in out] == ["Divertor"]


def test_each_chunk_is_checked_in_one_batch():
    v = StubVerifier()
    make_deep_cuts(40, make_topics(), {}, [], PROFILE, FakeLLM(), v, FIXTURE_NOW)
    assert [len(b) for b in v.prefetched] == [20, 20]


def test_dedupes_against_the_whole_library_not_just_the_prompt():
    library = [{"title": f"Old idea {i}"} for i in range(400)] + [{"title": "Tokamak"}]
    stub = StubLLM([{"cards": [_raw("Tokamak"), _raw("Stellarator")]}])
    out = make_deep_cuts(2, make_topics(), {}, library, PROFILE, stub, StubVerifier(), FIXTURE_NOW)
    assert [c["title"] for c in out] == ["Stellarator"]
    assert "Tokamak" not in stub.payloads[0]["covered"]  # the prompt stays capped at the newest 400
