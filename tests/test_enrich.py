from conftest import FIXTURES
from pipeline.enrich import Verifier, attach_images, first_figure, verify_holes


class Sleeps:
    def __init__(self):
        self.calls = []

    def __call__(self, s):
        self.calls.append(s)


def _hole(title, **kw):
    h = {"title": title, "hook": "h", "body": "b", "wiki": None, "url": None}
    h.update(kw)
    return h


def test_wiki_ok(fixture_http):
    v = Verifier(fixture_http, sleep=Sleeps())
    got = v.wiki("Tokamak")
    assert got["url"] == "https://en.wikipedia.org/wiki/Tokamak"
    assert got["image"].startswith("https://") and got["source"] == "Wikipedia"


def test_wiki_disambiguation_and_404_rejected(fixture_http):
    v = Verifier(fixture_http, sleep=Sleeps())
    assert v.wiki("Mercury") is None
    assert v.wiki("Definitely not a page") is None


def test_wiki_lookups_are_cached(fixture_http):
    v = Verifier(fixture_http, sleep=Sleeps())
    v.wiki("Tokamak")
    v.wiki("Tokamak")
    assert fixture_http.calls.count("https://en.wikipedia.org/api/rest_v1/page/summary/Tokamak") == 1


def test_arxiv_title_must_match(fixture_http):
    sleeps = Sleeps()
    v = Verifier(fixture_http, sleep=sleeps, arxiv_delay=3.0)
    ok = v.paper("https://arxiv.org/abs/1706.03762", "Attention Is All You Need (2017)")
    assert ok == {"url": "https://arxiv.org/abs/1706.03762", "image": None, "source": "arXiv"}
    assert v.paper("https://arxiv.org/abs/1706.03762v5", "Deep Residual Learning for Image Recognition") is None
    assert sleeps.calls and all(s == 3.0 for s in sleeps.calls)


def test_doi_via_crossref(fixture_http):
    v = Verifier(fixture_http, sleep=Sleeps())
    got = v.paper("https://doi.org/10.1002/j.1538-7305.1948.tb01338.x", "Shannon's A Mathematical Theory of Communication")
    assert got == {"url": "https://doi.org/10.1002/j.1538-7305.1948.tb01338.x", "image": None, "source": "DOI"}


def test_other_hosts_rejected(fixture_http):
    v = Verifier(fixture_http, sleep=Sleeps())
    assert v.paper("https://example.com/p", "Anything") is None
    assert v.paper("javascript:alert(1)", "Anything") is None


def test_verify_holes_keeps_only_verified(fixture_http):
    v = Verifier(fixture_http, sleep=Sleeps())
    holes = [
        _hole("Tokamak", wiki="Tokamak"),
        _hole("Made up", wiki="Definitely not a page"),
        _hole("Attention Is All You Need", url="https://arxiv.org/abs/1706.03762"),
        _hole("Mercury", wiki="Mercury", url="https://example.com/x"),
    ]
    out = verify_holes(holes, v)
    assert [h["title"] for h in out] == ["Tokamak", "Attention Is All You Need"]
    assert out[0]["source"] == "Wikipedia" and out[1]["source"] == "arXiv"
    assert "wiki" not in out[0] and out[0]["url"] == "https://en.wikipedia.org/wiki/Tokamak"


def test_first_figure():
    html = (FIXTURES / "arxiv_html.html").read_text(encoding="utf-8")
    assert first_figure(html, "https://arxiv.org/html/2612.00001") == "https://arxiv.org/html/2612.00001v1/x1.png"
    svg = (FIXTURES / "arxiv_html_svg.html").read_text(encoding="utf-8")
    assert first_figure(svg, "https://arxiv.org/html/2612.00002") == "https://arxiv.org/html/2612.00002v1/fig1.svg"
    assert first_figure("<html><img src='logo.svg'></html>", "https://arxiv.org/html/1") is None


def _card(aid, image=None, kind="paper"):
    return {"id": f"arxiv:{aid}", "kind": kind, "image": image}


def test_attach_images_order_cap_and_delay(fixture_http):
    sleeps = Sleeps()
    social = "https://cdn-thumbnails.huggingface.co/social-thumbnails/papers/2612.00002.png"
    cards = [
        _card("2612.00009", image="https://cdn-uploads.huggingface.co/x/fig.png"),  # real media: keep, no fetch
        _card("2612.00002", image=social),  # social thumbnail: try the arXiv figure first
        _card("2612.00001"),
        _card("2612.00003"),  # over the cap: stays without image
    ]
    attach_images(cards, fixture_http, sleep=sleeps, cap=2, delay=3.0)
    assert cards[0]["image"] == "https://cdn-uploads.huggingface.co/x/fig.png"
    assert cards[1]["image"] == "https://arxiv.org/html/2612.00002v1/fig1.svg"
    assert cards[2]["image"] == "https://arxiv.org/html/2612.00001v1/x1.png"
    assert cards[3]["image"] is None
    html_calls = [u for u in fixture_http.calls if "/html/" in u]
    assert len(html_calls) == 2 and sleeps.calls == [3.0, 3.0]


def test_attach_images_keeps_social_thumbnail_when_no_figure(fixture_http):
    social = "https://cdn-thumbnails.huggingface.co/social-thumbnails/papers/2612.00777.png"
    cards = [_card("2612.00777", image=social)]  # html page 404s in fixtures
    attach_images(cards, fixture_http, sleep=Sleeps(), cap=5, delay=0)
    assert cards[0]["image"] == social
