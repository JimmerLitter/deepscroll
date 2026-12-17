import json
from datetime import timedelta

from conftest import FIXTURE_NOW
from pipeline.models import Settings
from pipeline.state import State, added_last_24h, load_state, prune


def _ago(**kw):
    return (FIXTURE_NOW - timedelta(**kw)).isoformat()


def test_load_state_missing_dir_is_empty(tmp_path):
    s = load_state(tmp_path / "nope")
    assert s.seen == {} and s.fresh == [] and s.deepcuts == []


def test_load_state_corrupt_files_are_empty(tmp_path):
    (tmp_path / "fresh.json").write_text("{bad", encoding="utf-8")
    (tmp_path / "seen.json").write_text("[1, 2]", encoding="utf-8")  # wrong type
    (tmp_path / "deepcuts.json").write_text(json.dumps([{"id": "dc:1", "title": "x"}, "junk", {"no": "id"}]),
                                            encoding="utf-8")
    s = load_state(tmp_path)
    assert s.fresh == [] and s.seen == {}
    assert [c["id"] for c in s.deepcuts] == ["dc:1"]


def test_prune_windows():
    state = State(
        seen={"old": _ago(days=46), "new": _ago(days=44), "bad": "not a date"},
        fresh=[{"id": "a", "added": _ago(days=15)}, {"id": "b", "added": _ago(days=13)}],
        deepcuts=[{"id": f"dc:{i}", "added": _ago(minutes=i)} for i in range(3005)],
    )
    out = prune(state, FIXTURE_NOW, Settings())
    assert list(out.seen) == ["new"]
    assert [c["id"] for c in out.fresh] == ["b"]
    assert len(out.deepcuts) == 3000 and out.deepcuts[0]["id"] == "dc:0"


def test_added_last_24h():
    state = State(fresh=[{"id": "a", "added": _ago(hours=23)}, {"id": "b", "added": _ago(hours=25)}])
    assert added_last_24h(state, FIXTURE_NOW) == 1
