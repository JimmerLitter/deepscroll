from datetime import datetime, timezone
from pathlib import Path

import pytest

from pipeline.http import FixtureHttp
from pipeline.models import Config, Profile, Settings, Source, Topic

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIXTURE_NOW = datetime(2026, 12, 17, 13, 30, tzinfo=timezone.utc)


def make_topics():
    return [
        Topic("ai", "AI", "#a78bfa", "frontier models"),
        Topic("robotics", "Robotics", "#f59e0b", "manipulation", arxiv=["cs.RO"]),
        Topic("ee", "EE", "#34d399", "power electronics", arxiv=["eess.SY"]),
        Topic("fusion-energy", "Fusion", "#fb7185", "tokamaks"),
    ]


def make_config(sources=None, settings=None, chain=None):
    return Config(
        topics=make_topics(),
        sources=sources or [],
        cat_topics={"cs.RO": "robotics", "eess.SY": "ee"},
        profile=Profile(reader="an engineer", banned_phrases=["game-changer", "groundbreaking"]),
        chain=chain or [],
        settings=settings or Settings(),
    )


@pytest.fixture
def fixture_http():
    return FixtureHttp(FIXTURES / "urls.json")


@pytest.fixture
def now():
    return FIXTURE_NOW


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
