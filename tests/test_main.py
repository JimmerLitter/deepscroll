import json
from urllib.parse import parse_qs, urlparse

import pytest

from conftest import FIXTURE_NOW, make_config
from pipeline.fake_llm import FakeLLM
from pipeline.llm import ChainLLM
from pipeline.main import run
from pipeline.http import Response
from pipeline.models import ChainEntry, Source

SOURCES = [
    Source("arxiv", "arXiv", "arxiv_rss", "https://fixture.test/arxiv", None, "paper"),
    Source("hugging-face-daily-papers", "Hugging Face Daily Papers", "hf_daily", "https://fixture.test/hf", "ai", "paper"),
    Source("hacker-news", "Hacker News", "hn_front", "https://fixture.test/hn", None, "news"),
    Source("ieee-spectrum", "IEEE Spectrum", "rss", "https://fixture.test/spectrum", "ee", "news"),
]
CHAIN = [ChainEntry("gemini", "g", "https://g/", "GEMINI_API_KEY")]


@pytest.fixture
def app_dir(tmp_path):
    d = tmp_path / "app"
    d.mkdir()
    (d / "index.html").write_text("<!doctype html>", encoding="utf-8")
    (d / "sw.js").write_text("const CACHE='deepscroll-__BUILD__';", encoding="utf-8")
    return d


class WikiOk:
    """Fixture HTTP, plus a Wikipedia that knows every title it is asked about."""

    def __init__(self, inner):
        self.inner = inner
        self.wiki_calls = 0

    def get(self, url):
        if url.startswith("https://en.wikipedia.org/w/api.php?"):
            self.wiki_calls += 1
            titles = parse_qs(urlparse(url).query)["titles"][0].split("|")
            pages = [{"ns": 0, "title": t, "pageid": i + 1, "fullurl": "https://en.wikipedia.org/wiki/" + t.replace(" ", "_")}
                     for i, t in enumerate(titles)]
            return Response(200, json.dumps({"query": {"pages": pages}}).encode(), {}, url)
        return self.inner.get(url)


class WikiMissing(WikiOk):
    """Fixture HTTP, plus a Wikipedia that has none of the titles it is asked about."""

    def get(self, url):
        if url.startswith("https://en.wikipedia.org/w/api.php?"):
            titles = parse_qs(urlparse(url).query)["titles"][0].split("|")
            pages = [{"ns": 0, "title": t, "missing": True} for t in titles]
            return Response(200, json.dumps({"query": {"pages": pages}}).encode(), {}, url)
        return self.inner.get(url)


class WikiOnlyRefills(WikiOk):
    """Fixture HTTP, plus a Wikipedia whose only articles are titles starting with 'Refill '."""

    def get(self, url):
        if url.startswith("https://en.wikipedia.org/w/api.php?"):
            titles = parse_qs(urlparse(url).query)["titles"][0].split("|")
            pages = [{"ns": 0, "title": t, "fullurl": "https://en.wikipedia.org/wiki/" + t.replace(" ", "_")}
                     if t.startswith("Refill ") else {"ns": 0, "title": t, "missing": True} for t in titles]
            return Response(200, json.dumps({"query": {"pages": pages}}).encode(), {}, url)
        return self.inner.get(url)


class RefillFake(FakeLLM):
    """The fake LLM, answering the refill request with titles only WikiOnlyRefills knows."""

    def complete_json(self, system, payload):
        if payload.get("task") != "rabbit_holes":
            return super().complete_json(system, payload)
        self.calls.append(payload)
        return {"cards": [{"id": c["id"], "rabbit_holes": [
            {"title": f"Refill {c['id']} {k}", "hook": "h", "body": "b", "wiki": f"Refill {c['id']} {k}"}
            for k in range(3)]} for c in payload["cards"]]}


def _data(out):
    return {n: json.loads((out / "data" / f"{n}.json").read_text(encoding="utf-8"))
            for n in ("fresh", "deepcuts", "seen", "meta")}


def test_full_run_end_to_end(tmp_path, app_dir, fixture_http):
    cfg = make_config(SOURCES)
    out1 = tmp_path / "site1"
    http = WikiOk(fixture_http)
    meta = run("full", cfg, tmp_path / "empty-state", out1, app_dir, http, FakeLLM(), FIXTURE_NOW,
               sleep=lambda s: None)
    d = _data(out1)
    assert meta["counts"]["new_this_run"] == 7 == len(d["fresh"])  # 8 items, one paper in both HF and arXiv
    assert all(len(c["rabbit_holes"]) == 3 for c in d["fresh"])
    assert all(h["url"].startswith("https://en.wikipedia.org/wiki/") for c in d["fresh"] for h in c["rabbit_holes"])
    assert len(d["deepcuts"]) == 40
    assert http.wiki_calls <= 3  # batched: one for the cards, one per deep-cut chunk
    assert len(d["seen"]) == 7
    by_id = {c["id"]: c for c in d["fresh"]}
    assert by_id["arxiv:2612.00001"]["image"] == "https://arxiv.org/html/2612.00001v1/x1.png"
    assert by_id["arxiv:2612.00002"]["image"] == "https://cdn-uploads.huggingface.co/x/fig.png"
    assert all(c["kind"] == "deepcut" and c["url"].startswith("https://") for c in d["deepcuts"])
    assert d["meta"]["sources"]["arxiv"]["ok"] is True and d["meta"]["note"] is None

    out2 = tmp_path / "site2"
    meta2 = run("full", cfg, out1 / "data", out2, app_dir, fixture_http, FakeLLM(), FIXTURE_NOW,
                sleep=lambda s: None)
    assert meta2["counts"]["new_this_run"] == 0
    assert len(_data(out2)["fresh"]) == 7


class NoNetwork:
    def get(self, url):
        raise AssertionError(f"network call in publish mode: {url}")


def test_publish_mode_no_network(tmp_path, app_dir):
    meta = run("publish", make_config(SOURCES), tmp_path / "empty", tmp_path / "site", app_dir, NoNetwork(), None,
               FIXTURE_NOW)
    assert meta["counts"]["fresh"] == 0
    assert "first drop" in meta["note"]


def test_publish_mode_keeps_previous_meta(tmp_path, app_dir, fixture_http):
    cfg = make_config(SOURCES)
    out1 = tmp_path / "site1"
    run("full", cfg, tmp_path / "empty", out1, app_dir, fixture_http, FakeLLM(), FIXTURE_NOW, sleep=lambda s: None)
    meta = run("publish", cfg, out1 / "data", tmp_path / "site2", app_dir, NoNetwork(), None, FIXTURE_NOW)
    assert meta["sources"]["arxiv"]["ok"] is True and meta["llm"]["used"] == ["fake/fake"]
    assert meta["counts"]["fresh"] == 7


def test_no_keys_full_run(tmp_path, app_dir, fixture_http):
    state = tmp_path / "state"
    state.mkdir()
    keep = [{"id": "keep", "added": FIXTURE_NOW.isoformat(), "rabbit_holes": []}]
    (state / "fresh.json").write_text(json.dumps(keep), encoding="utf-8")
    cfg = make_config(SOURCES, chain=CHAIN)
    meta = run("full", cfg, state, tmp_path / "site", app_dir, fixture_http, ChainLLM(CHAIN, env={}), FIXTURE_NOW,
               sleep=lambda s: None)
    assert meta["note"] == "no API keys configured"
    d = _data(tmp_path / "site")
    assert [c["id"] for c in d["fresh"]] == ["keep"] and d["seen"] == {}
    assert d["meta"]["llm"]["exhausted"] == {"gemini/g": "no key"}


def test_spent_daily_budget_skips_triage_and_keeps_candidates(tmp_path, app_dir, fixture_http):
    state = tmp_path / "state"
    state.mkdir()
    today = [{"id": f"t{i}", "added": FIXTURE_NOW.isoformat(), "rabbit_holes": []} for i in range(70)]
    (state / "fresh.json").write_text(json.dumps(today), encoding="utf-8")
    fake = FakeLLM()
    meta = run("full", make_config(SOURCES), state, tmp_path / "site", app_dir, WikiOk(fixture_http), fake,
               FIXTURE_NOW, sleep=lambda s: None)
    assert meta["counts"]["new_this_run"] == 0
    assert "triage" not in [c["task"] for c in fake.calls]  # no quota spent on items that can't be shown
    assert _data(tmp_path / "site")["seen"] == {}  # they stay eligible for the next run
    assert meta["counts"]["deepcuts_this_run"] > 0


def test_full_run_logs_phase_times_and_dropped_holes(tmp_path, app_dir, fixture_http):
    lines = []
    run("full", make_config(SOURCES), tmp_path / "empty", tmp_path / "site", app_dir, WikiMissing(fixture_http),
        FakeLLM(), FIXTURE_NOW, sleep=lambda s: None, log=lines.append)
    phases = [line.split(":")[0] for line in lines if line.startswith("phase ")]
    assert phases == ["phase fetch", "phase triage", "phase write", "phase verify", "phase refill", "phase images",
                      "phase deepcuts"]
    dropped = [line for line in lines if line.startswith("  dropped hole ")]
    assert len(dropped) == 21  # 7 cards x 3 holes, none of them on this Wikipedia
    assert all("wiki=" in line and "url=" in line for line in dropped)


def test_thin_cards_get_one_refill_round(tmp_path, app_dir, fixture_http):
    lines = []
    fake = RefillFake()
    run("full", make_config(SOURCES), tmp_path / "empty", tmp_path / "site", app_dir, WikiOnlyRefills(fixture_http), fake,
        FIXTURE_NOW, sleep=lambda s: None, log=lines.append)
    assert all(len(c["rabbit_holes"]) == 3 for c in _data(tmp_path / "site")["fresh"])
    refills = [p for p in fake.calls if p["task"] == "rabbit_holes"]
    assert len(refills) == 2  # 7 thin cards, 5 per request
    assert len(refills[0]["cards"][0]["avoid"]) == 3  # the 3 titles that failed the check
    assert [line for line in lines if line.startswith("phase refill:")][0].endswith(
        "21 rabbit holes added to 7 thin cards")
