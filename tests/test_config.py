import re
import shutil
from pathlib import Path

import pytest

from pipeline.config import ConfigError, load_config

CONFIG = Path(__file__).resolve().parent.parent / "config"


def _copy_config(tmp_path: Path) -> Path:
    shutil.copytree(CONFIG, tmp_path, dirs_exist_ok=True)
    return tmp_path


def _append_topics(cfg_dir: Path, text: str) -> None:
    with open(cfg_dir / "topics.toml", "a", encoding="utf-8") as f:
        f.write("\n" + text + "\n")


def test_default_topics_load():
    cfg = load_config(CONFIG)
    assert [t.id for t in cfg.topics] == ["ai", "robotics", "ee", "fusion-energy", "comms"]
    assert all(re.fullmatch(r"#[0-9a-fA-F]{6}", t.color) for t in cfg.topics)


def test_arxiv_categories_combined_into_one_source():
    cfg = load_config(CONFIG)
    arx = [s for s in cfg.sources if s.type == "arxiv_rss"]
    assert len(arx) == 1
    assert arx[0].url.startswith("https://rss.arxiv.org/rss/")
    assert "cs.RO" in arx[0].url
    assert arx[0].kind == "paper"
    assert cfg.cat_topics["cs.RO"] == "robotics"
    assert cfg.cat_topics["physics.plasm-ph"] == "fusion-energy"


def test_wide_net_sources_present():
    cfg = load_config(CONFIG)
    hn = [s for s in cfg.sources if s.type == "hn_front"]
    assert len(hn) == 1 and hn[0].topic is None


def test_adding_a_topic_block_needs_no_code(tmp_path):
    d = _copy_config(tmp_path)
    _append_topics(
        d,
        '[[topic]]\nid = "space"\nlabel = "Space"\ncolor = "#38bdf8"\n'
        'interests = "launch vehicles, satellites"\narxiv = ["astro-ph.IM"]\n'
        'arxiv_queries = ["reusable rocket engine"]\n'
        '[[topic.feed]]\nlabel = "SpaceNews"\nurl = "https://spacenews.com/feed/"\n',
    )
    cfg = load_config(d)
    assert "space" in [t.id for t in cfg.topics]
    assert any(s.topic == "space" and s.type == "rss" for s in cfg.sources)
    assert cfg.cat_topics["astro-ph.IM"] == "space"
    q = [s for s in cfg.sources if s.type == "arxiv_query"]
    assert len(q) == 1 and q[0].topic == "space"
    assert q[0].url.startswith("https://export.arxiv.org/api/query?search_query=")


def test_duplicate_source_ids_rejected(tmp_path):
    d = _copy_config(tmp_path)
    _append_topics(
        d,
        '[[topic]]\nid = "dup"\nlabel = "Dup"\ncolor = "#111111"\ninterests = "x"\n'
        '[[topic.feed]]\nlabel = "Same Name"\nurl = "https://a.example/feed"\n'
        '[[topic.feed]]\nlabel = "Same Name"\nurl = "https://b.example/feed"\n',
    )
    with pytest.raises(ConfigError, match="duplicate source id"):
        load_config(d)


def test_topic_missing_id_rejected(tmp_path):
    d = _copy_config(tmp_path)
    _append_topics(d, '[[topic]]\nlabel = "No Id"\ncolor = "#111111"\ninterests = "x"\n')
    with pytest.raises(ConfigError, match="id"):
        load_config(d)


def test_chain_order_and_settings():
    cfg = load_config(CONFIG)
    assert cfg.chain[0].provider == "gemini"
    assert cfg.chain[0].key_env == "GEMINI_API_KEY"
    assert cfg.chain[-1].provider == "groq"
    s = cfg.settings
    assert (s.daily_target, s.per_run_max, s.min_score, s.topic_cap, s.min_per_topic) == (70, 35, 6.0, 0.4, 2)
    assert (s.fresh_days, s.seen_days, s.max_age_days) == (14, 45, 3)
    assert (s.deepcuts_per_run, s.deepcuts_seed, s.deepcuts_cap) == (7, 40, 3000)
    assert (s.arxiv_figure_cap, s.arxiv_delay_s) == (25, 3.0)


def test_profile_has_banned_phrases():
    cfg = load_config(CONFIG)
    assert "game-changer" in cfg.profile.banned_phrases
    assert cfg.profile.reader
