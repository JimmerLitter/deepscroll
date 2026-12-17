import pytest

from pipeline.fake_llm import FakeLLM
from pipeline.llm import ChainLLM, LLMBadOutput, LLMExhausted, TransportError
from pipeline.models import ChainEntry

G1 = ChainEntry("gemini", "g-flash", "https://g/", "GEMINI_API_KEY", rpm=10, triage_batch=150, card_batch=10)
G2 = ChainEntry("gemini", "g-lite", "https://g/", "GEMINI_API_KEY", rpm=10, triage_batch=150, card_batch=8)
Q1 = ChainEntry("groq", "openai/gpt-oss-120b", "https://q/", "GROQ_API_KEY", rpm=10, triage_batch=60, card_batch=3)
BOTH = {"GEMINI_API_KEY": "g", "GROQ_API_KEY": "q"}


class FakeTime:
    def __init__(self):
        self.t = 0.0
        self.sleeps = []

    def clock(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(round(s, 3))
        self.t += s


class ScriptedTransport:
    """Per-model list of results; an int is an HTTP error status, a str is the reply content."""

    def __init__(self, script):
        self.script = {k: list(v) for k, v in script.items()}
        self.calls = []

    def __call__(self, entry, api_key, system, user):
        self.calls.append((entry.model, api_key, user))
        step = self.script[entry.model].pop(0)
        if isinstance(step, int):
            raise TransportError(step)
        if isinstance(step, Exception):
            raise step
        return step


def _llm(chain, env, script):
    ft = FakeTime()
    tr = ScriptedTransport(script)
    return ChainLLM(chain, env, transport=tr, sleep=ft.sleep, clock=ft.clock), tr, ft


def test_skips_entries_without_keys():
    llm, tr, _ = _llm([G1, Q1], {"GROQ_API_KEY": "q"}, {"openai/gpt-oss-120b": ['{"ok": 1}']})
    assert llm.complete_json("sys", {"task": "x"}) == {"ok": 1}
    rep = llm.report()
    assert rep["used"] == ["groq/openai/gpt-oss-120b"]
    assert rep["exhausted"]["gemini/g-flash"] == "no key"
    assert tr.calls[0][1] == "q"


def test_429_retries_then_falls_over():
    llm, tr, ft = _llm([G1, Q1], BOTH, {"g-flash": [429, 429, 429], "openai/gpt-oss-120b": ['{"a": 1}']})
    assert llm.complete_json("sys", {"task": "x"}) == {"a": 1}
    assert 10 in ft.sleeps and 20 in ft.sleeps
    assert "gemini/g-flash" in llm.report()["exhausted"]


def test_auth_error_falls_over_without_retry():
    llm, tr, ft = _llm([G1, Q1], BOTH, {"g-flash": [401], "openai/gpt-oss-120b": ['{"a": 1}']})
    llm.complete_json("sys", {"task": "x"})
    assert [c[0] for c in tr.calls] == ["g-flash", "openai/gpt-oss-120b"]
    assert llm.report()["exhausted"]["gemini/g-flash"] == "http 401"


def test_server_error_retried_once():
    llm, tr, ft = _llm([G1], BOTH, {"g-flash": [503, '{"a": 2}']})
    assert llm.complete_json("sys", {"task": "x"}) == {"a": 2}
    assert 5 in ft.sleeps


def test_second_server_error_drops_the_model():
    # An overloaded model returned 503s in streaks in real runs; a third try only burned more time.
    llm, tr, ft = _llm([G1, G2], BOTH, {"g-flash": [503, 500], "g-lite": ['{"a": 2}']})
    assert llm.complete_json("sys", {"task": "x"}) == {"a": 2}
    assert [c[0] for c in tr.calls] == ["g-flash", "g-flash", "g-lite"]
    assert 15 not in ft.sleeps
    assert llm.report()["exhausted"]["gemini/g-flash"] == "unavailable (500)"


def test_timeout_drops_the_model_without_a_retry():
    # Healthy calls took at most ~60 s; one that hangs for the whole 120 s timeout cost 2 more minutes per retry.
    hang = TransportError(0, None, "APITimeoutError", timed_out=True)
    llm, tr, ft = _llm([G1, G2], BOTH, {"g-flash": [hang], "g-lite": ['{"a": 3}']})
    assert llm.complete_json("sys", {"task": "x"}) == {"a": 3}
    assert [c[0] for c in tr.calls] == ["g-flash", "g-lite"]
    assert llm.report()["exhausted"]["gemini/g-flash"] == "unavailable (timed out)"


@pytest.mark.parametrize("name,timed_out", [("APITimeoutError", True), ("APIConnectionError", False)])
def test_transport_tells_a_timeout_from_a_connection_error(monkeypatch, name, timed_out):
    import httpx2
    import openai
    from pipeline.llm import openai_transport

    class Client:
        def __init__(self, **kw):
            self.chat = self.completions = self

        def create(self, **kw):
            raise getattr(openai, name)(request=httpx2.Request("POST", "https://g/chat/completions"))

    monkeypatch.setattr(openai, "OpenAI", Client)
    with pytest.raises(TransportError) as err:
        openai_transport(G1, "key", "sys", "user")
    assert err.value.status == 0 and err.value.timed_out is timed_out


def test_bad_json_retried_once():
    llm, tr, _ = _llm([G1], BOTH, {"g-flash": ["nope", '```json\n{"a": 1}\n```']})
    assert llm.complete_json("sys", {"task": "x"}) == {"a": 1}
    assert "not valid JSON" in tr.calls[1][2]


def test_bad_json_twice_raises():
    llm, _, _ = _llm([G1], BOTH, {"g-flash": ["nope", "still nope"]})
    with pytest.raises(LLMBadOutput):
        llm.complete_json("sys", {"task": "x"})


def test_all_exhausted():
    llm, _, _ = _llm([G1, Q1], BOTH, {"g-flash": [429] * 3, "openai/gpt-oss-120b": [429] * 3})
    with pytest.raises(LLMExhausted):
        llm.complete_json("sys", {"task": "x"})


def test_no_keys_at_all():
    llm, _, _ = _llm([G1, Q1], {}, {})
    with pytest.raises(LLMExhausted):
        llm.complete_json("sys", {"task": "x"})
    assert set(llm.report()["exhausted"].values()) == {"no key"}


def test_pacing():
    llm, _, ft = _llm([G1], BOTH, {"g-flash": ['{"a": 1}', '{"a": 2}']})
    llm.complete_json("sys", {"task": "x"})
    llm.complete_json("sys", {"task": "x"})
    assert ft.sleeps == [6.0]


def test_batch_sizes_follow_current_entry():
    llm, _, _ = _llm([G2, Q1], BOTH, {"g-lite": [401], "openai/gpt-oss-120b": ['{"a": 1}']})
    assert llm.card_batch == 8 and llm.triage_batch == 150
    llm.complete_json("sys", {"task": "x"})
    assert llm.card_batch == 3 and llm.triage_batch == 60


def test_fake_llm_triage_scores_every_id():
    out = FakeLLM().complete_json("s", {"task": "triage", "topics": ["ai", "ee"],
                                        "items": [{"id": "a", "hint": "ee"}, {"id": "b", "hint": None}]})
    got = {s["id"]: s for s in out["scores"]}
    assert set(got) == {"a", "b"}
    assert got["a"]["topic"] == "ee" and got["b"]["topic"] == "ai"
    assert all(6 <= s["score"] <= 10 for s in got.values())


def test_fake_llm_cards_and_deepcuts():
    fake = FakeLLM()
    cards = fake.complete_json("s", {"task": "cards", "items": [
        {"id": "x", "topic": "ai", "title": "A title", "summary": "Some summary."}]})["cards"]
    assert cards[0]["id"] == "x" and len(cards[0]["rabbit_holes"]) == 3
    dc = fake.complete_json("s", {"task": "deepcuts", "n": 4, "topics": ["ai", "ee"], "hot": {},
                                  "covered": ["tokamak"]})["cards"]
    assert len(dc) == 4 and len({c["title"] for c in dc}) == 4
    assert all(c["title"].lower() != "tokamak" for c in dc)
    assert fake.report() == {"used": ["fake/fake"], "exhausted": {}}


def test_logs_each_call_with_outcome_error_type_and_duration():
    lines, ft = [], FakeTime()
    script = [TransportError(0, None, "APIConnectionError"), '{"a": 1}']

    def transport(entry, api_key, system, user):
        ft.t += 7  # every call takes 7 s
        step = script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    llm = ChainLLM([G1], BOTH, transport=transport, sleep=ft.sleep, clock=ft.clock, log=lines.append)
    assert llm.complete_json("sys", {"task": "x"}) == {"a": 1}
    assert len(lines) == 2
    assert lines[0] == "llm gemini/g-flash: failed (network error APIConnectionError) after 7s"
    assert lines[1].startswith("llm gemini/g-flash: ok after 7s")
