"""Fetch every configured source and normalize to Items. A failing source never fails the run."""
from __future__ import annotations

import hashlib
import html
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser

from .http import Http
from .models import Config, Item, Source
from .textutil import clean_text

IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif")
_ARXIV_ID = re.compile(r"(\d{4}\.\d{4,5})(?:v\d+)?")
_IMG_SRC = re.compile(r"<img[^>]+src=[\"']([^\"']+)[\"']", re.I)
_DROP_PARAMS = ("utm_", "fbclid", "gclid", "mc_cid", "mc_eid", "ref")

__all__ = ["clean_text", "fetch_all", "item_id_for_url", "parse_arxiv_rss", "parse_arxiv_query",
           "parse_hf_daily", "parse_hn", "parse_rss"]


class NotAFeed(ValueError):
    pass


def item_id_for_url(url: str) -> str:
    p = urlsplit(url.strip())
    query = sorted((k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                   if not k.lower().startswith(_DROP_PARAMS))
    path = p.path.rstrip("/")
    canon = urlunsplit((p.scheme.lower(), p.netloc.lower(), path, urlencode(query), ""))
    return "url:" + hashlib.sha1(canon.encode()).hexdigest()[:16]


def _iso(struct_time=None, text: str | None = None) -> str | None:
    if struct_time:
        return datetime(*struct_time[:6], tzinfo=timezone.utc).isoformat()
    if text:
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()
    return None


def _is_image_url(u: str | None) -> bool:
    return bool(u) and u.startswith(("http://", "https://")) and urlsplit(u).path.lower().endswith(IMAGE_EXT)


def _parse_feed(content: bytes):
    f = feedparser.parse(content)
    if not f.get("version"):
        raise NotAFeed("response is not an RSS/Atom feed")
    return f


def _rss_image(e) -> str | None:
    for m in e.get("media_content", []) or []:
        url = m.get("url")
        if url and (m.get("medium") == "image" or str(m.get("type", "")).startswith("image/") or _is_image_url(url)):
            return url
    for m in e.get("media_thumbnail", []) or []:
        if m.get("url"):
            return m["url"]
    for enc in e.get("enclosures", []) or []:
        if str(enc.get("type", "")).startswith("image/") and enc.get("href"):
            return enc["href"]
    blob = e.get("summary", "") + " ".join(c.get("value", "") for c in e.get("content", []) or [])
    m = _IMG_SRC.search(blob)
    if m:
        src = html.unescape(m.group(1))
        if src.startswith(("http://", "https://")):
            return src
    return None


def parse_rss(content: bytes, source: Source, cat_topics: dict | None = None) -> list[Item]:
    items = []
    for e in _parse_feed(content).entries:
        url, title = e.get("link"), clean_text(e.get("title"), 300)
        if not url or not title:
            continue
        body = e.get("summary") or next((c.get("value") for c in e.get("content", []) or []), "")
        items.append(Item(
            id=item_id_for_url(url), kind=source.kind, source=source.id, source_label=source.label,
            title=title, url=url,
            published=_iso(e.get("published_parsed") or e.get("updated_parsed")) or "",
            summary=clean_text(body, 1500), image=_rss_image(e), topic_hint=source.topic,
        ))
    return items


def _strip_arxiv_prefix(summary: str) -> str:
    i = summary.find("Abstract:")
    return summary[i + len("Abstract:"):] if i != -1 else summary


def parse_arxiv_rss(content: bytes, source: Source, cat_topics: dict | None = None) -> list[Item]:
    cat_topics = cat_topics or {}
    items = []
    for e in _parse_feed(content).entries:
        if e.get("arxiv_announce_type", "new") not in ("new", "cross"):
            continue
        m = _ARXIV_ID.search(e.get("link", "") or e.get("id", ""))
        if not m:
            continue
        aid = m.group(1)
        cats = [t.get("term") for t in e.get("tags", []) or []]
        hint = next((cat_topics[c] for c in cats if c in cat_topics), source.topic)
        items.append(Item(
            id=f"arxiv:{aid}", kind="paper", source=source.id, source_label="arXiv",
            title=clean_text(e.get("title"), 300), url=f"https://arxiv.org/abs/{aid}",
            published=_iso(e.get("published_parsed")) or "",
            summary=clean_text(_strip_arxiv_prefix(e.get("summary", "")), 1500), topic_hint=hint,
        ))
    return items


def parse_arxiv_query(content: bytes, source: Source, cat_topics: dict | None = None) -> list[Item]:
    items = []
    for e in _parse_feed(content).entries:
        m = _ARXIV_ID.search(e.get("id", "") or e.get("link", ""))
        if not m:
            continue
        aid = m.group(1)
        items.append(Item(
            id=f"arxiv:{aid}", kind="paper", source=source.id, source_label="arXiv",
            title=clean_text(e.get("title"), 300), url=f"https://arxiv.org/abs/{aid}",
            published=_iso(e.get("published_parsed")) or "",
            summary=clean_text(e.get("summary"), 1500), topic_hint=source.topic,
        ))
    return items


def parse_hf_daily(content: bytes, source: Source, cat_topics: dict | None = None) -> list[Item]:
    items = []
    for d in json.loads(content):
        p = d.get("paper") or {}
        aid = p.get("id")
        if not aid or not _ARXIV_ID.fullmatch(aid):
            continue
        media = (d.get("mediaUrls") or []) + (p.get("mediaUrls") or [])
        image = next((u for u in media if _is_image_url(u)), None) or d.get("thumbnail")
        items.append(Item(
            id=f"arxiv:{aid}", kind="paper", source=source.id, source_label="Hugging Face",
            title=clean_text(p.get("title") or d.get("title"), 300), url=f"https://arxiv.org/abs/{aid}",
            published=_iso(text=p.get("submittedOnDailyAt") or d.get("publishedAt") or p.get("publishedAt")) or "",
            summary=clean_text(p.get("summary"), 1500), image=image, topic_hint=source.topic,
            signals={"hf_upvotes": int(p.get("upvotes") or 0)},
        ))
    return items


def parse_hn(content: bytes, source: Source, cat_topics: dict | None = None) -> list[Item]:
    items = []
    for h in json.loads(content).get("hits", []):
        title = clean_text(h.get("title"), 300)
        if not title:
            continue
        url = h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}"
        items.append(Item(
            id=item_id_for_url(url), kind="news", source=source.id, source_label="Hacker News",
            title=title, url=url, published=_iso(text=h.get("created_at")) or "",
            summary=clean_text(h.get("story_text"), 1500), topic_hint=source.topic,
            signals={"hn_points": int(h.get("points") or 0), "hn_comments": int(h.get("num_comments") or 0)},
        ))
    return items


PARSERS = {
    "rss": parse_rss,
    "arxiv_rss": parse_arxiv_rss,
    "arxiv_query": parse_arxiv_query,
    "hf_daily": parse_hf_daily,
    "hn_front": parse_hn,
}


def _fetch_one(src: Source, http: Http, cat_topics: dict) -> list[Item]:
    resp = http.get(src.url)
    if resp.status != 200:
        raise IOError(f"HTTP {resp.status}" + (f" {resp.headers.get('error')}" if resp.headers.get("error") else ""))
    return PARSERS[src.type](resp.content, src, cat_topics)


def fetch_all(cfg: Config, http: Http, now: datetime) -> tuple[list[Item], dict[str, dict]]:
    cutoff = now - timedelta(days=cfg.settings.max_age_days)
    items: list[Item] = []
    health: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        futures = [(src, ex.submit(_fetch_one, src, http, cfg.cat_topics)) for src in cfg.sources]
        for src, fut in futures:
            try:
                got = fut.result()
            except Exception as e:  # one bad source must not sink the run
                health[src.id] = {"ok": False, "items": 0, "error": f"{type(e).__name__}: {e}"[:200]}
                continue
            fresh = []
            for it in got:
                if not it.published:
                    it.published = now.isoformat()
                if datetime.fromisoformat(it.published) >= cutoff:
                    fresh.append(it)
            health[src.id] = {"ok": True, "items": len(got), "error": None}
            items.extend(fresh)
    return items, health
