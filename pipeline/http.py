"""Tiny HTTP layer: stdlib for real requests, a fixture map for tests."""
from __future__ import annotations

import gzip
import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

USER_AGENT = "deepscroll-feed/0.1 (personal feed reader)"
MAX_BYTES = 10_000_000


@dataclass
class Response:
    status: int  # 0 = network error
    content: bytes
    headers: dict = field(default_factory=dict)
    url: str = ""

    def json(self):
        return json.loads(self.content)


class Http(Protocol):
    def get(self, url: str) -> Response: ...


class RealHttp:
    def __init__(self, timeout: float = 20.0):
        self.timeout = timeout

    def get(self, url: str) -> Response:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                body, status, final = r.read(MAX_BYTES), r.status, r.url
                headers = {k.lower(): v for k, v in r.headers.items()}
        except urllib.error.HTTPError as e:
            body, status, final = (e.read() or b""), e.code, url
            headers = {k.lower(): v for k, v in (e.headers or {}).items()}
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            return Response(0, b"", {"error": str(e)[:200]}, url)
        if headers.get("content-encoding") == "gzip":
            try:
                body = gzip.decompress(body)
            except OSError:
                pass
        return Response(status, body, headers, final)


class FixtureHttp:
    """Serves files from a URL->[status, filename] map. Unknown URLs get 404."""

    def __init__(self, map_path: Path):
        self.map_path = Path(map_path)
        self.map = json.loads(self.map_path.read_text(encoding="utf-8"))
        self.calls: list[str] = []

    def get(self, url: str) -> Response:
        self.calls.append(url)
        if url not in self.map:
            return Response(404, b"", {}, url)
        status, name = self.map[url]
        content = (self.map_path.parent / name).read_bytes() if name else b""
        return Response(status, content, {}, url)
