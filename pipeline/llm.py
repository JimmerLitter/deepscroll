"""A chain of free LLMs behind one call. Paces itself, backs off, and falls over to the next model.

Every model speaks the OpenAI-compatible chat API (Gemini and Groq both do).
"""
from __future__ import annotations

import json
import re
import time
from typing import Callable, Mapping

from .models import ChainEntry

NUDGE = "\n\nYour last reply was not valid JSON. Reply with one JSON object only."


class LLMError(Exception):
    pass


class LLMExhausted(LLMError):
    """Every model in the chain is out of quota, failing, or has no key."""


class LLMBadOutput(LLMError):
    """The model would not produce a JSON object, even after a nudge."""


class TransportError(Exception):
    def __init__(self, status: int, retry_after: float | None = None, message: str = "", timed_out: bool = False):
        super().__init__(f"HTTP {status} {message}".strip())
        self.status = status
        self.retry_after = retry_after
        self.message = message
        self.timed_out = timed_out


class _EntryDone(Exception):
    """Internal: this entry is now exhausted; try the next one."""


Transport = Callable[[ChainEntry, str, str, str], str]


def _retry_after(err) -> float | None:
    try:
        value = err.response.headers.get("retry-after")
        return float(value) if value else None
    except (AttributeError, ValueError, TypeError):
        return None


def openai_transport(entry: ChainEntry, api_key: str, system: str, user: str) -> str:
    from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI, RateLimitError

    client = OpenAI(base_url=entry.base_url, api_key=api_key, max_retries=0, timeout=120)
    try:
        resp = client.chat.completions.create(
            model=entry.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_object"},
            **entry.extra,
        )
    except RateLimitError as e:
        raise TransportError(429, _retry_after(e), "rate limited") from None
    except APIStatusError as e:
        status = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", 0)
        raise TransportError(int(status), _retry_after(e), type(e).__name__) from None
    except APITimeoutError:  # a subclass of APIConnectionError, so it has to be caught first
        raise TransportError(0, None, "APITimeoutError", timed_out=True) from None
    except APIConnectionError as e:
        raise TransportError(0, None, type(e).__name__) from None
    if not resp.choices:
        return ""
    return resp.choices[0].message.content or ""


def parse_json_object(content: str) -> dict | None:
    """Parse a JSON object, tolerating code fences or chatter around it."""
    text = (content or "").strip()
    for candidate in (text, text[text.find("{"): text.rfind("}") + 1] if "{" in text else ""):
        if not candidate:
            continue
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data
    return None


class ChainLLM:
    def __init__(self, chain: list[ChainEntry], env: Mapping[str, str], transport: Transport = openai_transport,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
                 log: Callable[[str], None] = lambda line: None):
        self.chain = list(chain)
        self.log = log
        self.env = env
        self.transport = transport
        self.sleep = sleep
        self.clock = clock
        self.used: list[str] = []
        self.exhausted: dict[str, str] = {e.name: "no key" for e in self.chain if not env.get(e.key_env)}
        self._last_call: dict[str, float] = {}
        self._last_entry = self.chain[0] if self.chain else None

    @property
    def current(self) -> ChainEntry | None:
        entry = next((e for e in self.chain if e.name not in self.exhausted), None)
        if entry is not None:
            self._last_entry = entry
        return entry

    @property
    def triage_batch(self) -> int:
        entry = self.current or self._last_entry
        return entry.triage_batch if entry else 1

    @property
    def card_batch(self) -> int:
        entry = self.current or self._last_entry
        return entry.card_batch if entry else 1

    def report(self) -> dict:
        return {"used": list(self.used), "exhausted": dict(self.exhausted)}

    def complete_json(self, system: str, payload: dict) -> dict:
        user = json.dumps(payload, ensure_ascii=False)
        while True:
            entry = self.current
            if entry is None:
                raise LLMExhausted("every model in the chain is exhausted")
            try:
                data = parse_json_object(self._call(entry, system, user))
                if data is None:
                    data = parse_json_object(self._call(entry, system, user + NUDGE))
                    if data is None:
                        raise LLMBadOutput(f"{entry.name} did not return a JSON object")
                return data
            except _EntryDone:
                continue

    def _pace(self, entry: ChainEntry) -> None:
        last = self._last_call.get(entry.name)
        if last is None:
            return
        wait = 60.0 / max(entry.rpm, 1) - (self.clock() - last)
        if wait > 0:
            self.sleep(wait)

    def _exhaust(self, entry: ChainEntry, reason: str):
        self.exhausted[entry.name] = reason
        raise _EntryDone

    def _call(self, entry: ChainEntry, system: str, user: str) -> str:
        key = self.env[entry.key_env]
        rate_retries = server_retries = 0
        while True:
            self._pace(entry)
            started = self.clock()
            try:
                out = self.transport(entry, key, system, user)
            except TransportError as e:
                self._last_call[entry.name] = self.clock()
                what = " ".join(str(x) for x in (e.status or "network error", e.message) if x)
                self.log(f"llm {entry.name}: failed ({what}) after {self.clock() - started:.0f}s")
                if e.status == 429:
                    if rate_retries < 2:
                        self.sleep(min(e.retry_after or 10 * 2 ** rate_retries, 60))
                        rate_retries += 1
                        continue
                    self._exhaust(entry, "rate limited (429)")
                if e.status == 0 or e.status >= 500:
                    # One quick retry; a second failure or a 120 s hang means the model is overloaded, and in
                    # real runs more retries only burned minutes before the chain moved on anyway.
                    if server_retries < 1 and not e.timed_out:
                        self.sleep(5)
                        server_retries += 1
                        continue
                    self._exhaust(entry, "unavailable (timed out)" if e.timed_out
                                  else f"unavailable ({e.status or 'network error'})")
                self._exhaust(entry, f"http {e.status}")
            self._last_call[entry.name] = self.clock()
            self.log(f"llm {entry.name}: ok after {self.clock() - started:.0f}s "
                     f"({len(user)} chars in, {len(out)} out)")
            if entry.name not in self.used:
                self.used.append(entry.name)
            return out
