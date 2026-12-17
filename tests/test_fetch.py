from datetime import timedelta

from conftest import FIXTURES, make_config
from pipeline.fetch import (
    clean_text,
    fetch_all,
    item_id_for_url,
    parse_arxiv_rss,
    parse_hf_daily,
    parse_hn,
    parse_rss,
)
from pipeline.models import Source

ARXIV = Source("arxiv", "arXiv", "arxiv_rss", "https://fixture.test/arxiv", None, "paper")
HF = Source("hugging-face-daily-papers", "Hugging Face Daily Papers", "hf_daily", "https://fixture.test/hf", "ai", "paper")
HN = Source("hacker-news", "Hacker News", "hn_front", "https://fixture.test/hn", None, "news")
SPECTRUM = Source("ieee-spectrum", "IEEE Spectrum", "rss", "https://fixture.test/spectrum", "ee", "news")
DOWN = Source("down", "Down", "rss", "https://fixture.test/down", "ee", "news")
BROKEN = Source("broken", "Broken", "rss", "https://fixture.test/broken", "ee", "news")
CATS = {"cs.RO": "robotics", "eess.SY": "ee"}


def _read(name):
    return (FIXTURES / name).read_bytes()


def test_arxiv_rss_keeps_new_and_cross_skips_replace():
    items = parse_arxiv_rss(_read("arxiv_rss.xml"), ARXIV, CATS)
    assert {i.id for i in items} == {"arxiv:2612.00001", "arxiv:2612.00002"}
    by_id = {i.id: i for i in items}
    assert by_id["arxiv:2612.00001"].topic_hint == "robotics"
    assert by_id["arxiv:2612.00002"].topic_hint == "ee"  # first category that maps to a topic
    assert all(i.kind == "paper" and i.url.startswith("https://arxiv.org/abs/") for i in items)


def test_arxiv_summary_drops_announce_prefix_and_html():
    items = parse_arxiv_rss(_read("arxiv_rss.xml"), ARXIV, CATS)
    s = {i.id: i for i in items}["arxiv:2612.00001"].summary
    assert s.startswith("We train a five-fingered hand")
    assert "<b>" not in s and "Announce Type" not in s


def test_clean_text_strips_html_unescapes_keeps_latex():
    assert clean_text("<p>Q&amp;A <b>x</b> $\\alpha$</p>", 100) == "Q&A x $\\alpha$"
    long = clean_text("word " * 2000, 1500)
    assert len(long) <= 1500 and long.endswith("…")


def test_title_entities_unescaped():
    items = parse_arxiv_rss(_read("arxiv_rss.xml"), ARXIV, CATS)
    t = {i.id: i for i in items}["arxiv:2612.00001"].title
    assert "& sim-to-real" in t and "$\\alpha$" in t


def test_hf_daily():
    items = parse_hf_daily(_read("hf_daily.json"), HF, CATS)
    by_id = {i.id: i for i in items}
    a = by_id["arxiv:2612.00002"]
    assert a.signals["hf_upvotes"] == 42
    assert a.image == "https://cdn-uploads.huggingface.co/x/fig.png"  # first image, skipping the mp4
    assert a.published.startswith("2026-12-16")  # when it hit the daily list
    b = by_id["arxiv:2612.00004"]
    assert b.image == "https://cdn-thumbnails.huggingface.co/social-thumbnails/papers/2612.00004.png"
    assert a.topic_hint == "ai"


def test_rss_images():
    items = parse_rss(_read("spectrum.xml"), SPECTRUM, CATS)
    assert items[0].image == "https://spectrum.ieee.org/media-library/gan.jpg"
    assert items[1].image == "https://spectrum.ieee.org/media-library/tok.jpg?id=1&width=1200"
    assert items[0].summary == "GaN & SiC parts push wall chargers past 98%."
    assert items[0].topic_hint == "ee" and items[0].source_label == "IEEE Spectrum"


def test_hn_items():
    items = parse_hn(_read("hn.json"), HN, CATS)
    assert items[0].signals["hn_points"] == 312
    assert items[1].url == "https://news.ycombinator.com/item?id=1002"
    assert all(i.kind == "news" for i in items)


def test_canonical_url_id():
    assert item_id_for_url("https://X.com/a/?utm_source=y#frag") == item_id_for_url("https://x.com/a")
    assert item_id_for_url("https://x.com/a?id=1") != item_id_for_url("https://x.com/a?id=2")
    assert item_id_for_url("https://x.com/a").startswith("url:")


def test_fetch_all_ok_sources(fixture_http, now):
    cfg = make_config([ARXIV, HF, HN, SPECTRUM])
    items, health = fetch_all(cfg, fixture_http, now)
    assert health["arxiv"] == {"ok": True, "items": 2, "error": None}
    assert all(h["ok"] for h in health.values())
    assert len(items) == 2 + 2 + 2 + 2


def test_old_items_dropped(fixture_http, now):
    cfg = make_config([SPECTRUM])
    items, health = fetch_all(cfg, fixture_http, now + timedelta(days=10))
    assert items == []
    assert health["ieee-spectrum"]["ok"] is True


def test_broken_and_failing_sources_recorded(fixture_http, now):
    cfg = make_config([DOWN, BROKEN, SPECTRUM])
    items, health = fetch_all(cfg, fixture_http, now)
    assert health["down"]["ok"] is False and "500" in health["down"]["error"]
    assert health["broken"]["ok"] is False and health["broken"]["error"]
    assert health["ieee-spectrum"]["ok"] is True
    assert len(items) == 2
