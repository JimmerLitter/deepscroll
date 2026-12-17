import json

import pytest

from conftest import FIXTURE_NOW, make_config
from pipeline.publish import build_meta, write_site
from pipeline.state import State


@pytest.fixture
def app_dir(tmp_path):
    d = tmp_path / "app"
    (d / "tests").mkdir(parents=True)
    (d / "index.html").write_text("<!doctype html><title>Deepscroll</title>", encoding="utf-8")
    (d / "sw.js").write_text("const CACHE = 'deepscroll-__BUILD__';", encoding="utf-8")
    (d / "tests" / "rank.test.mjs").write_text("// test", encoding="utf-8")
    return d


def test_build_meta():
    cfg = make_config()
    meta = build_meta(cfg, FIXTURE_NOW, {"arxiv": {"ok": True, "items": 2, "error": None}},
                      {"used": ["fake/fake"], "exhausted": {}}, {"new_this_run": 3}, note=None)
    assert meta["generated_at"] == FIXTURE_NOW.isoformat()
    assert [t["id"] for t in meta["topics"]] == cfg.topic_ids
    assert set(meta["topics"][0]) == {"id", "label", "color"}
    assert meta["sources"]["arxiv"]["ok"] is True and meta["counts"]["new_this_run"] == 3
    assert meta["llm"]["used"] == ["fake/fake"] and meta["note"] is None


def test_write_site(tmp_path, app_dir):
    out = tmp_path / "site"
    state = State(seen={"a": "x"}, fresh=[{"id": "a"}], deepcuts=[{"id": "dc:1"}])
    meta = build_meta(make_config(), FIXTURE_NOW, {}, {"used": [], "exhausted": {}}, {}, None)
    write_site(app_dir, out, state, meta)
    assert (out / "index.html").exists() and (out / ".nojekyll").exists()
    assert not (out / "tests").exists()
    for name in ("fresh", "deepcuts", "seen", "meta"):
        assert (out / "data" / f"{name}.json").exists()
    assert json.loads((out / "data" / "fresh.json").read_text(encoding="utf-8")) == [{"id": "a"}]
    sw = (out / "sw.js").read_text(encoding="utf-8")
    assert "__BUILD__" not in sw and "deepscroll-" in sw


def test_write_site_build_id_changes_with_content(tmp_path, app_dir):
    meta = build_meta(make_config(), FIXTURE_NOW, {}, {"used": [], "exhausted": {}}, {}, None)
    write_site(app_dir, tmp_path / "s1", State(), meta)
    (app_dir / "index.html").write_text("<!doctype html><title>Deepscroll v2</title>", encoding="utf-8")
    write_site(app_dir, tmp_path / "s2", State(), meta)
    assert (tmp_path / "s1" / "sw.js").read_text() != (tmp_path / "s2" / "sw.js").read_text()


def test_write_site_refuses_dangerous_out_dir(tmp_path, app_dir):
    with pytest.raises(ValueError):
        write_site(app_dir, app_dir.parent, State(), {})
