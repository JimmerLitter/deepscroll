"""Plain data shapes shared by the pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Topic:
    id: str
    label: str
    color: str
    interests: str
    arxiv: list[str] = field(default_factory=list)
    arxiv_queries: list[str] = field(default_factory=list)


@dataclass
class Source:
    id: str
    label: str
    type: str  # rss | hf_daily | hn_front | arxiv_rss | arxiv_query
    url: str
    topic: str | None = None
    kind: str = "news"  # paper | news


@dataclass
class ChainEntry:
    provider: str
    model: str
    base_url: str
    key_env: str
    rpm: int = 5
    triage_batch: int = 100
    card_batch: int = 5
    extra: dict = field(default_factory=dict)

    @property
    def name(self) -> str:
        return f"{self.provider}/{self.model}"


@dataclass
class Profile:
    reader: str
    interests_note: str = ""
    anti_interests: list[str] = field(default_factory=list)
    tone: str = ""
    banned_phrases: list[str] = field(default_factory=list)
    good_hooks: list[str] = field(default_factory=list)
    bad_hooks: list[str] = field(default_factory=list)


@dataclass
class Settings:
    daily_target: int = 70
    per_run_max: int = 35
    min_score: float = 6.0
    topic_cap: float = 0.4
    min_per_topic: int = 2
    fresh_days: int = 14
    seen_days: int = 45
    max_age_days: int = 3
    deepcuts_per_run: int = 7
    deepcuts_seed: int = 40
    deepcuts_cap: int = 3000
    arxiv_figure_cap: int = 25
    arxiv_delay_s: float = 3.0


@dataclass
class Config:
    topics: list[Topic]
    sources: list[Source]
    cat_topics: dict[str, str]
    profile: Profile
    chain: list[ChainEntry]
    settings: Settings

    @property
    def topic_ids(self) -> list[str]:
        return [t.id for t in self.topics]


@dataclass
class Item:
    id: str
    kind: str
    source: str
    source_label: str
    title: str
    url: str
    published: str  # ISO-8601 UTC
    summary: str
    image: str | None = None
    topic_hint: str | None = None
    signals: dict = field(default_factory=dict)
