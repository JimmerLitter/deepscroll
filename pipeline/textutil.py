"""Small text helpers shared across the pipeline."""
from __future__ import annotations

import html
import re

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def trim_words(s: str, limit: int) -> str:
    """Cut to at most `limit` chars at a word boundary, ending with an ellipsis."""
    s = s.strip()
    if len(s) <= limit:
        return s
    cut = s[: limit - 1]
    if " " in cut:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,;:.-–—") + "…"


def clean_text(s: str | None, limit: int) -> str:
    """HTML or text -> plain text: drop tags, unescape entities, collapse whitespace, trim."""
    if not s:
        return ""
    s = _TAG.sub(" ", s)
    s = html.unescape(s)
    s = _WS.sub(" ", s).strip()
    return trim_words(s, limit)


def norm_title(s: str) -> str:
    """Lowercase alphanumerics only, for duplicate detection."""
    return " ".join(re.findall(r"[a-z0-9]+", s.lower()))
