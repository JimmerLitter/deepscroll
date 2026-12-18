"""Check that every rabbit hole / deep cut points at a real source, and find card images."""
from __future__ import annotations

import re
import time
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import unquote, urlencode, urljoin

import feedparser

from .http import Http
from .textutil import norm_title

WIKI_API = "https://en.wikipedia.org/w/api.php?"
WIKI_BATCH = 50  # titles per request (API limit for normal clients)
WIKI_PARAMS = {"action": "query", "format": "json", "formatversion": "2", "redirects": "1",
               "prop": "info|pageprops|pageimages", "inprop": "url", "ppprop": "disambiguation",
               "piprop": "thumbnail", "pithumbsize": "400", "pilimit": "50"}
RETRYABLE = {0, 429, 500, 502, 503, 504}
_ODD_HYPHENS = str.maketrans({"‐": "-", "‑": "-"})  # typographic hyphens: no real title uses them
_CAP_WORD = re.compile(r"\(?[A-Z][a-z]+\)?")
MAX_CASE_WORDS = 4  # at most 15 variants per title


def wiki_query_url(titles: list[str]) -> str:
    return WIKI_API + urlencode({**WIKI_PARAMS, "titles": "|".join(titles)})


def clean_wiki_title(title: str) -> str:
    """Undo what models do to Wikipedia titles: URL encoding, underscores and typographic hyphens."""
    t = unquote(title) if "%" in title else title
    return re.sub(r"\s+", " ", t.replace("_", " ").translate(_ODD_HYPHENS)).strip()


def case_variants(title: str) -> list[str]:
    """Wikipedia capitalizes only a title's first word, but models title-case concepts ("Vision Transformer").
    Returns the title with its capitalized words after the first lowercased, in every combination, fewest first;
    proper nouns stay right in some of them ("Hidden Markov model")."""
    parts = re.split(r"([ \-])", title)
    caps = [i for i in range(2, len(parts), 2) if _CAP_WORD.fullmatch(parts[i])][:MAX_CASE_WORDS]
    out = []
    for mask in sorted(range(1, 2 ** len(caps)), key=lambda m: bin(m).count("1")):
        p = list(parts)
        for bit, i in enumerate(caps):
            if mask >> bit & 1:
                p[i] = p[i].lower()
        out.append("".join(p))
    return out


def _retry_after(headers: dict) -> float | None:
    try:
        return float((headers or {}).get("retry-after", ""))
    except ValueError:
        return None
_ARXIV_ABS = re.compile(r"^https?://(?:www\.)?arxiv\.org/abs/(\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?/?$")
_DOI = re.compile(r"^https?://(?:dx\.)?doi\.org/(10\.\d{4,9}/\S+)$")
_SOCIAL_THUMB = "social-thumbnails"


def titles_match(a: str, b: str) -> bool:
    na, nb = norm_title(a), norm_title(b)
    if not na or not nb:
        return False
    if na in nb or nb in na:
        return True
    ta, tb = set(na.split()), set(nb.split())
    return len(ta & tb) / len(ta | tb) >= 0.5


class Verifier:
    def __init__(self, http: Http, sleep: Callable[[float], None] = time.sleep, arxiv_delay: float = 3.0,
                 wiki_delay: float = 1.0):
        self.http = http
        self.sleep = sleep
        self.arxiv_delay = arxiv_delay
        self.wiki_delay = wiki_delay
        self._wiki_cache: dict[str, dict | None] = {}
        self._wiki_calls = 0
        self._wiki_down = False  # Wikipedia kept refusing: verify nothing more against it this run

    def prefetch(self, titles: list[str]) -> None:
        """Look titles up in batches so a run makes a handful of Wikipedia requests, not hundreds. Titles missing
        as written get one more batch with their capitalization fixed."""
        names = [clean_wiki_title(t) for t in titles if isinstance(t, str)]
        self._lookup(names)
        self._lookup([v for n in names if n in self._wiki_cache and self._wiki_cache[n] is None
                      for v in case_variants(n)])

    def wiki(self, title: str) -> dict | None:
        name = clean_wiki_title(title) if isinstance(title, str) else ""
        if name not in self._wiki_cache:
            self.prefetch([name])
        for n in [name] + case_variants(name):
            if self._wiki_cache.get(n):
                return self._wiki_cache[n]
        return None

    def _lookup(self, names: list[str]) -> None:
        todo: list[str] = []
        for k in names:
            if k and "|" not in k and k not in self._wiki_cache and k not in todo:
                todo.append(k)
        for i in range(0, len(todo), WIKI_BATCH):
            if self._wiki_down:
                return
            self._wiki_batch(todo[i: i + WIKI_BATCH])

    def _wiki_get(self, url: str) -> dict | None:
        for attempt in range(3):
            if self._wiki_calls:
                self.sleep(self.wiki_delay)
            self._wiki_calls += 1
            resp = self.http.get(url)
            if resp.status == 200:
                try:
                    data = resp.json()
                except ValueError:
                    return None
                return data if isinstance(data, dict) else None
            if resp.status not in RETRYABLE:
                return None
            if attempt < 2:
                self.sleep(min(60.0, _retry_after(resp.headers) or 5.0 * (attempt + 1)))
        return None

    def _wiki_batch(self, batch: list[str]) -> None:
        data = self._wiki_get(wiki_query_url(batch))
        if data is None:
            self._wiki_down = True  # unknown is not "missing": leave these titles uncached
            return
        q = data.get("query") or {}
        alias: dict[str, str] = {}
        for m in (q.get("normalized") or []) + (q.get("redirects") or []):
            if isinstance(m, dict) and isinstance(m.get("from"), str) and isinstance(m.get("to"), str):
                alias[m["from"]] = m["to"]
        pages = {p.get("title"): p for p in q.get("pages") or [] if isinstance(p, dict)}
        for t in batch:
            name = t
            for _ in range(3):  # normalized -> redirect target
                name = alias.get(name, name)
            p = pages.get(name) or {}
            ok = (p.get("ns") == 0 and not p.get("missing") and not p.get("invalid")
                  and "disambiguation" not in (p.get("pageprops") or {})
                  and str(p.get("fullurl", "")).startswith("https://en.wikipedia.org/wiki/"))
            self._wiki_cache[t] = ({"url": p["fullurl"], "image": (p.get("thumbnail") or {}).get("source"),
                                    "source": "Wikipedia"} if ok else None)

    def paper(self, url: str, title: str) -> dict | None:
        url = (url or "").strip()
        m = _ARXIV_ABS.match(url)
        if m:
            aid = m.group(1)
            self.sleep(self.arxiv_delay)
            resp = self.http.get(f"https://export.arxiv.org/api/query?id_list={aid}")
            if resp.status != 200:
                return None
            entries = feedparser.parse(resp.content).entries
            real = entries[0].get("title", "") if entries else ""
            if real and real.strip().lower() != "error" and titles_match(real, title):
                return {"url": f"https://arxiv.org/abs/{aid}", "image": None, "source": "arXiv"}
            return None
        m = _DOI.match(url)
        if m:
            doi = m.group(1)
            resp = self.http.get(f"https://api.crossref.org/works/{doi}")
            if resp.status != 200:
                return None
            try:
                real = ((resp.json().get("message") or {}).get("title") or [""])[0]
            except (ValueError, AttributeError, IndexError):
                return None
            if real and titles_match(real, title):
                return {"url": f"https://doi.org/{doi}", "image": None, "source": "DOI"}
        return None


def verify_holes(holes: list[dict], verifier: Verifier) -> list[dict]:
    out = []
    for h in holes:
        found = verifier.wiki(h["wiki"]) if h.get("wiki") else None
        if found is None and h.get("url"):
            found = verifier.paper(h["url"], h["title"])
        if found:
            out.append({"title": h["title"], "hook": h["hook"], "body": h["body"], **found})
    return out


class _FigureFinder(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found: str | None = None

    def handle_starttag(self, tag, attrs):
        if self.found:
            return
        a = dict(attrs)
        if "ltx_graphics" not in (a.get("class") or ""):
            return
        if tag == "img" and a.get("src"):
            self.found = a["src"]
        elif tag == "object" and a.get("data"):
            self.found = a["data"]


def first_figure(html: str, base_url: str) -> str | None:
    """First LaTeXML figure graphic on an arXiv HTML page, as an absolute URL."""
    finder = _FigureFinder()
    try:
        finder.feed(html)
    except Exception:  # malformed markup: no figure
        return None
    if not finder.found:
        return None
    url = urljoin(base_url, finder.found)
    return url if url.startswith("https://") else None


def attach_images(cards: list[dict], http: Http, sleep: Callable[[float], None] = time.sleep, cap: int = 25,
                  delay: float = 3.0) -> None:
    """Papers without a real image (none, or only a generated social thumbnail) get their first arXiv figure."""
    fetched = 0
    for card in cards:
        if card.get("kind") != "paper" or not str(card.get("id", "")).startswith("arxiv:"):
            continue
        image = card.get("image")
        if image and _SOCIAL_THUMB not in image:
            continue
        if fetched >= cap:
            continue
        aid = card["id"].split(":", 1)[1]
        page = f"https://arxiv.org/html/{aid}"
        sleep(delay)
        fetched += 1
        resp = http.get(page)
        if resp.status != 200:
            continue
        fig = first_figure(resp.content.decode("utf-8", "replace"), page)
        if fig:
            card["image"] = fig
