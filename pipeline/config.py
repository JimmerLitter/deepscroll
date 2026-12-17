"""Load config/*.toml into a Config. Topics are data: adding a [[topic]] block needs no code."""
from __future__ import annotations

import dataclasses
import re
import tomllib
from pathlib import Path
from urllib.parse import quote_plus

from .models import ChainEntry, Config, Profile, Settings, Source, Topic

SOURCE_TYPES = {"rss", "hf_daily", "hn_front", "arxiv_rss", "arxiv_query"}


class ConfigError(Exception):
    pass


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _read(path: Path, required: bool = True) -> dict:
    if not path.exists():
        if required:
            raise ConfigError(f"missing config file: {path.name}")
        return {}
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path.name}: {e}") from e


def _need(block: dict, key: str, where: str):
    if key not in block or block[key] in ("", None):
        raise ConfigError(f"{where}: missing required field '{key}'")
    return block[key]


def _feed_source(feed: dict, topic: str | None, where: str) -> Source:
    label = _need(feed, "label", where)
    url = _need(feed, "url", where)
    typ = feed.get("type", "rss")
    if typ not in SOURCE_TYPES:
        raise ConfigError(f"{where}: unknown source type '{typ}'")
    return Source(id=slug(label), label=label, type=typ, url=url, topic=topic, kind=feed.get("kind", "news"))


def load_config(config_dir: Path) -> Config:
    config_dir = Path(config_dir)
    topics: list[Topic] = []
    sources: list[Source] = []
    cat_topics: dict[str, str] = {}

    for i, block in enumerate(_read(config_dir / "topics.toml").get("topic", [])):
        where = f"topics.toml topic #{i + 1}"
        tid = _need(block, "id", where)
        color = _need(block, "color", f"topic '{tid}'")
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ConfigError(f"topic '{tid}': color must look like #RRGGBB")
        topic = Topic(
            id=tid,
            label=_need(block, "label", f"topic '{tid}'"),
            color=color,
            interests=_need(block, "interests", f"topic '{tid}'"),
            arxiv=list(block.get("arxiv", [])),
            arxiv_queries=list(block.get("arxiv_queries", [])),
        )
        if topic.id in [t.id for t in topics]:
            raise ConfigError(f"duplicate topic id '{topic.id}'")
        topics.append(topic)
        for feed in block.get("feed", []):
            sources.append(_feed_source(feed, topic.id, f"topic '{tid}' feed"))
        for cat in topic.arxiv:
            cat_topics[cat] = topic.id
        for q in topic.arxiv_queries:
            url = (
                "https://export.arxiv.org/api/query?search_query="
                + quote_plus(f'all:"{q}"')
                + "&sortBy=submittedDate&sortOrder=descending&max_results=25"
            )
            sources.append(Source(id=f"arxiv-q-{slug(q)[:40]}", label="arXiv", type="arxiv_query",
                                  url=url, topic=topic.id, kind="paper"))

    if not topics:
        raise ConfigError("topics.toml defines no topics")

    if cat_topics:
        sources.append(Source(id="arxiv", label="arXiv", type="arxiv_rss",
                              url="https://rss.arxiv.org/rss/" + "+".join(cat_topics), kind="paper"))

    for i, feed in enumerate(_read(config_dir / "sources.toml", required=False).get("source", [])):
        sources.append(_feed_source(feed, None, f"sources.toml source #{i + 1}"))

    seen_ids: set[str] = set()
    for s in sources:
        if s.id in seen_ids:
            raise ConfigError(f"duplicate source id '{s.id}' (two sources share a label)")
        seen_ids.add(s.id)

    prof = _read(config_dir / "profile.toml")
    profile = Profile(
        reader=_need(prof, "reader", "profile.toml"),
        interests_note=prof.get("interests_note", ""),
        anti_interests=list(prof.get("anti_interests", [])),
        tone=prof.get("tone", ""),
        banned_phrases=[p.lower() for p in prof.get("banned_phrases", [])],
        good_hooks=list(prof.get("good_hooks", [])),
        bad_hooks=list(prof.get("bad_hooks", [])),
    )

    chain = []
    for i, m in enumerate(_read(config_dir / "llm.toml").get("model", [])):
        where = f"llm.toml model #{i + 1}"
        chain.append(ChainEntry(
            provider=_need(m, "provider", where), model=_need(m, "model", where),
            base_url=_need(m, "base_url", where), key_env=_need(m, "key_env", where),
            rpm=int(m.get("rpm", 5)), triage_batch=int(m.get("triage_batch", 100)),
            card_batch=int(m.get("card_batch", 5)), extra=dict(m.get("extra", {})),
        ))
    if not chain:
        raise ConfigError("llm.toml defines no models")

    raw_settings = _read(config_dir / "settings.toml", required=False)
    known = {f.name for f in dataclasses.fields(Settings)}
    unknown = set(raw_settings) - known
    if unknown:
        raise ConfigError(f"settings.toml: unknown keys {sorted(unknown)}")
    settings = Settings(**raw_settings)

    return Config(topics=topics, sources=sources, cat_topics=cat_topics, profile=profile,
                  chain=chain, settings=settings)
