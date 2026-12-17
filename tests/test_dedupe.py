from pipeline.dedupe import merge_and_filter
from pipeline.models import Item


def _item(id, source, title="T", **kw):
    base = dict(kind="paper", source_label=source, url="https://x.test/" + id, published="2026-12-16T00:00:00+00:00",
                summary="s")
    base.update(kw)
    return Item(id=id, source=source, title=title, **base)


def test_merges_same_paper_from_hf_and_arxiv():
    hf = _item("arxiv:1", "hugging-face-daily-papers", topic_hint="ai", signals={"hf_upvotes": 42},
               image="https://cdn-uploads.huggingface.co/x/fig.png", source_label="Hugging Face")
    ax = _item("arxiv:1", "arxiv", topic_hint="ee", source_label="arXiv", summary="the longer abstract text")
    out = merge_and_filter([hf, ax], seen={})
    assert len(out) == 1
    m = out[0]
    assert m.signals["hf_upvotes"] == 42
    assert m.topic_hint == "ee"  # arXiv category beats the HF feed's topic
    assert m.source_label == "arXiv"
    assert m.image == "https://cdn-uploads.huggingface.co/x/fig.png"
    assert m.summary == "the longer abstract text"


def test_seen_ids_removed():
    out = merge_and_filter([_item("a", "x"), _item("b", "x")], seen={"a": "2026-12-01T00:00:00+00:00"})
    assert [i.id for i in out] == ["b"]


def test_same_title_from_two_news_sources_kept_once():
    a = _item("url:1", "ieee-spectrum", title="GaN chargers hit 98% efficiency!", kind="news")
    b = _item("url:2", "ee-times", title="GaN Chargers Hit 98% Efficiency", kind="news")
    out = merge_and_filter([a, b], seen={})
    assert [i.id for i in out] == ["url:1"]


def test_does_not_mutate_inputs():
    a = _item("arxiv:1", "hf", signals={"hf_upvotes": 1})
    b = _item("arxiv:1", "arxiv", signals={"x": 2})
    merge_and_filter([a, b], seen={})
    assert a.signals == {"hf_upvotes": 1}
