"""Check that every rabbit hole / deep cut points at a real source, and find card images."""
from __future__ import annotations

import re
import time
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import quote, urljoin

import feedparser

from .http import Http
from .textutil import norm_title

WIKI_SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/"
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
    def __init__(self, http: Http, sleep: Callable[[float], None] = time.sleep, arxiv_delay: float = 3.0):
        self.http = http
        self.sleep = sleep
        self.arxiv_delay = arxiv_delay
        self._wiki_cache: dict[str, dict | None] = {}

    def wiki(self, title: str) -> dict | None:
        key = title.strip()
        if key in self._wiki_cache:
            return self._wiki_cache[key]
        result = None
        resp = self.http.get(WIKI_SUMMARY + quote(key.replace(" ", "_"), safe="_()',.-"))
        if resp.status == 200:
            try:
                d = resp.json()
            except ValueError:
                d = {}
            page = ((d.get("content_urls") or {}).get("desktop") or {}).get("page")
            if d.get("type") == "standard" and page:
                result = {"url": page, "image": (d.get("thumbnail") or {}).get("source"), "source": "Wikipedia"}
        self._wiki_cache[key] = result
        return result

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
