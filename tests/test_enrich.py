import json
from urllib.parse import parse_qs, urlparse

from conftest import FIXTURES
from pipeline.enrich import (Verifier, attach_images, case_variants, clean_wiki_title, first_figure, verify_holes,
                             wiki_query_url)
from pipeline.http import Response


class Sleeps:
    def __init__(self):
        self.calls = []

    def __call__(self, s):
        self.calls.append(s)


def _hole(title, **kw):
    h = {"title": title, "hook": "h", "body": "b", "wiki": None, "url": None}
    h.update(kw)
    return h


class ScriptedHttp:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url):
        self.calls.append(url)
        return self.responses.pop(0) if self.responses else Response(404, b"", {}, url)


class KnownWiki:
    """A Wikipedia API that has exactly these article titles."""

    def __init__(self, titles):
        self.titles = set(titles)
        self.calls = []

    def get(self, url):
        self.calls.append(url)
        asked = parse_qs(urlparse(url).query)["titles"][0].split("|")
        pages = [{"ns": 0, "title": t, "fullurl": "https://en.wikipedia.org/wiki/" + t.replace(" ", "_")}
                 if t in self.titles else {"ns": 0, "title": t, "missing": True} for t in asked]
        return Response(200, json.dumps({"query": {"pages": pages}}).encode(), {}, url)


def _batch(name="wiki_query.json"):
    return Response(200, (FIXTURES / name).read_bytes(), {}, "x")


def test_prefetch_is_one_request_and_rejects_bad_pages():
    http = ScriptedHttp([_batch()])
    v = Verifier(http, sleep=Sleeps())
    v.prefetch(["tokamak", "GaN", "Mercury", "Nope zzqx", "tokamak"])
    assert len(http.calls) == 1 and "titles=tokamak%7CGaN%7CMercury%7CNope+zzqx" in http.calls[0]
    got = v.wiki("tokamak")
    assert got["url"] == "https://en.wikipedia.org/wiki/Tokamak" and got["source"] == "Wikipedia"
    assert got["image"].startswith("https://")
    assert v.wiki("GaN")["url"] == "https://en.wikipedia.org/wiki/Gallium_nitride"  # redirect followed
    assert v.wiki("Mercury") is None  # disambiguation page
    assert v.wiki("Nope zzqx") is None  # missing page
    assert len(http.calls) == 1


def test_prefetch_batches_of_50_with_pacing():
    empty = Response(200, b'{"query": {"pages": []}}', {}, "x")
    http = ScriptedHttp([empty, empty, empty])
    sleeps = Sleeps()
    Verifier(http, sleep=sleeps, wiki_delay=1.0).prefetch([f"T{i}" for i in range(120)])
    assert len(http.calls) == 3 and sleeps.calls == [1.0, 1.0]


def test_wiki_429_is_retried_after_retry_after():
    http = ScriptedHttp([Response(429, b"slow down", {"retry-after": "7"}, "x"), _batch()])
    sleeps = Sleeps()
    v = Verifier(http, sleep=sleeps)
    v.prefetch(["tokamak", "GaN", "Mercury", "Nope zzqx"])
    assert v.wiki("tokamak") is not None and 7.0 in sleeps.calls


def test_wiki_gives_up_for_the_run_when_throttled():
    http = ScriptedHttp([Response(429, b"", {}, "x")] * 3)
    v = Verifier(http, sleep=Sleeps())
    assert v.wiki("Tokamak") is None and len(http.calls) == 3
    assert v.wiki("Stellarator") is None and len(http.calls) == 3  # no more Wikipedia calls this run


def test_wiki_titles_are_cleaned_before_lookup():
    # Seen in a real run: titles copied out of URLs, and typographic hyphens that no real title uses.
    assert clean_wiki_title("Kullback%E2%80%93Leibler_divergence") == "Kullback\u2013Leibler divergence"
    assert clean_wiki_title(" Phase\u2011locked\u2010loop  design ") == "Phase-locked-loop design"
    assert clean_wiki_title("100% renewable energy") == "100% renewable energy"


def test_case_variants_lowercase_capitalized_words_after_the_first():
    assert case_variants("Vision Transformer") == ["Vision transformer"]
    assert case_variants("Hidden Markov Model") == ["Hidden markov Model", "Hidden Markov model", "Hidden markov model"]
    assert case_variants("Phase-Locked Loop")[-1] == "Phase-locked loop"
    assert case_variants("Kullback\u2013Leibler Divergence") == ["Kullback\u2013Leibler divergence"]
    assert case_variants("Transformer (Machine Learning)")[-1] == "Transformer (machine learning)"
    assert case_variants("MOSFET") == [] and case_variants("Kalman filter") == []
    assert len(case_variants("Aa Bb Cc Dd Ee Ff")) == 15  # capped at 4 words


def test_missing_titles_get_one_more_batch_with_capitalization_fixed():
    wiki = KnownWiki({"Vision transformer", "Kullback\u2013Leibler divergence", "Hidden Markov model"})
    v = Verifier(wiki, sleep=Sleeps())
    v.prefetch(["Vision Transformer", "Kullback%E2%80%93Leibler_divergence", "Hidden Markov Model", "Made Up Thing"])
    assert len(wiki.calls) == 2  # the titles as written, then capitalization variants of the missing ones
    assert v.wiki("Vision Transformer")["url"] == "https://en.wikipedia.org/wiki/Vision_transformer"
    assert v.wiki("Kullback%E2%80%93Leibler_divergence")["url"].endswith("/Kullback\u2013Leibler_divergence")
    assert v.wiki("Hidden Markov Model")["url"].endswith("/Hidden_Markov_model")
    assert v.wiki("Made Up Thing") is None
    assert len(wiki.calls) == 2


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
