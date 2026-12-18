"""Run the pipeline. `full` fetches + writes new cards; `publish` only rebuilds the site from saved state."""
from __future__ import annotations

import argparse
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .config import load_config
from .dedupe import merge_and_filter
from .deepcuts import make_deep_cuts
from .enrich import Verifier, attach_images, verify_holes
from .fake_llm import FakeLLM
from .fetch import fetch_all
from .http import FixtureHttp, RealHttp
from .llm import ChainLLM, LLMExhausted
from .models import Config
from .publish import build_meta, write_site
from .state import added_last_24h, load_state, prune, read_json
from .triage import daily_budget, select, triage
from .writer import MIN_HOLES, refill_holes, write_cards

NO_CARDS_YET = "No cards yet: the first drop lands after the next scheduled run."


def _exhausted_note(report: dict, partial: bool) -> str:
    reasons = set((report or {}).get("exhausted", {}).values())
    if reasons and reasons == {"no key"}:
        return "no API keys configured"
    return ("AI quota ran out mid-run; published a partial update" if partial
            else "AI quota ran out; nothing new this run")


def run(mode: str, cfg: Config, state_dir: Path, out_dir: Path, app_dir: Path, http, llm, now: datetime,
        sleep=time.sleep, clock=time.monotonic, log=lambda line: None) -> dict:
    state = prune(load_state(state_dir), now, cfg.settings)
    prev_meta = read_json(Path(state_dir) / "meta.json", dict, {})

    if mode == "publish":
        counts = {**prev_meta.get("counts", {}), "fresh": len(state.fresh), "deepcuts": len(state.deepcuts)}
        meta = build_meta(cfg, now, prev_meta.get("sources", {}), prev_meta.get("llm", {"used": [], "exhausted": {}}),
                          counts, prev_meta.get("note") if prev_meta else NO_CARDS_YET)
        meta["generated_at"] = prev_meta.get("generated_at", now.isoformat())
        meta["published_at"] = now.isoformat()
        if not state.fresh and not state.deepcuts and not meta["note"]:
            meta["note"] = NO_CARDS_YET
        write_site(app_dir, out_dir, state, meta)
        return meta

    mark = clock()

    def phase(name: str, detail: str = "") -> None:  # one log line per phase, so a slow run shows where time went
        nonlocal mark
        took, mark = clock() - mark, clock()
        log(f"phase {name}: {took:.0f}s" + (f", {detail}" if detail else ""))

    items, health = fetch_all(cfg, http, now)
    candidates = merge_and_filter(items, state.seen)
    phase("fetch", f"{len(items)} items, {len(candidates)} not seen before")
    new_cards: list[dict] = []
    deep: list[dict] = []
    note = None
    try:
        added = added_last_24h(state, now)
        picks = []
        if daily_budget(cfg.settings, added) > 0:  # a spent budget leaves candidates unseen for the next run
            scores = triage(candidates, cfg.topics, cfg.profile, llm)
            for cid in scores:
                state.seen[cid] = now.isoformat()
            picks = select(candidates, scores, cfg.topic_ids, cfg.settings, added)
            phase("triage", f"{len(scores)} scored, {len(picks)} picked")
        new_cards, partial = write_cards(picks, cfg.topics, cfg.profile, llm, now)
        phase("write", f"{len(new_cards)} cards")
        verifier = Verifier(http, sleep=sleep, arxiv_delay=cfg.settings.arxiv_delay_s)
        verifier.prefetch([h["wiki"] for c in new_cards for h in c["rabbit_holes"] if h.get("wiki")])
        kept = total = 0
        dropped: dict[str, list[str]] = {}
        for card in new_cards:
            holes = card["rabbit_holes"]
            card["rabbit_holes"] = verify_holes(holes, verifier)
            total, kept = total + len(holes), kept + len(card["rabbit_holes"])
            ok = {h["title"] for h in card["rabbit_holes"]}
            for h in holes:
                if h["title"] not in ok:
                    dropped.setdefault(card["id"], []).append(h["title"])
                    log(f"  dropped hole {h['title']!r} wiki={h.get('wiki')!r} url={h.get('url')!r}")
        phase("verify", f"{kept}/{total} rabbit holes verified")
        thin = sum(len(c["rabbit_holes"]) < MIN_HOLES for c in new_cards)
        if thin and not partial:  # one more ask for cards whose links failed; a liked card should open rabbit holes
            refilled, partial = refill_holes(new_cards, dropped, cfg.topics, cfg.profile, llm, verifier)
            phase("refill", f"{refilled} rabbit holes added to {thin} thin cards")
        attach_images(new_cards, http, sleep=sleep, cap=cfg.settings.arxiv_figure_cap, delay=cfg.settings.arxiv_delay_s)
        phase("images")
        if partial:
            note = _exhausted_note(llm.report(), partial=True)
        else:
            n = cfg.settings.deepcuts_per_run if state.deepcuts else cfg.settings.deepcuts_seed
            hot = Counter(topic for _, _, topic in picks)
            deep = make_deep_cuts(n, cfg.topics, dict(hot), state.deepcuts, cfg.profile, llm, verifier, now)
            phase("deepcuts", f"{len(deep)} added")
    except LLMExhausted:
        note = _exhausted_note(llm.report(), partial=bool(new_cards))

    state.fresh = new_cards + state.fresh
    state.deepcuts = deep + state.deepcuts
    state = prune(state, now, cfg.settings)
    counts = {"new_this_run": len(new_cards), "deepcuts_this_run": len(deep), "candidates": len(candidates),
              "fresh": len(state.fresh), "deepcuts": len(state.deepcuts)}
    if note is None and not state.fresh and not state.deepcuts:
        note = NO_CARDS_YET
    meta = build_meta(cfg, now, health, llm.report(), counts, note)
    meta["published_at"] = now.isoformat()
    write_site(app_dir, out_dir, state, meta)
    return meta


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Deepscroll feed pipeline")
    p.add_argument("--mode", choices=["full", "publish"], default="full")
    p.add_argument("--config", default="config")
    p.add_argument("--state-dir", required=True, help="previous run's data/ directory (may not exist)")
    p.add_argument("--out", required=True, help="build directory for the site (gets replaced)")
    p.add_argument("--app", default="app")
    p.add_argument("--fake-llm", action="store_true", help="use the offline fake LLM (no keys needed)")
    p.add_argument("--fixtures", help="serve HTTP from this fixture URL map instead of the network")
    p.add_argument("--now", help="ISO time to pretend it is (testing)")
    a = p.parse_args(argv)

    cfg = load_config(Path(a.config))
    http = FixtureHttp(Path(a.fixtures)) if a.fixtures else RealHttp()
    sleep = (lambda s: None) if a.fixtures else time.sleep
    log = lambda line: print(line, flush=True)  # noqa: E731 - flushed so the Actions log shows progress live
    llm = None
    if a.mode == "full":
        llm = FakeLLM() if a.fake_llm else ChainLLM(cfg.chain, os.environ, log=log)
    now = datetime.fromisoformat(a.now.replace("Z", "+00:00")) if a.now else datetime.now(timezone.utc)
    meta = run(a.mode, cfg, Path(a.state_dir), Path(a.out), Path(a.app), http, llm, now, sleep=sleep, log=log)
    c = meta.get("counts", {})
    bad = [k for k, v in (meta.get("sources") or {}).items() if not v.get("ok")]
    print(f"deepscroll {a.mode}: new={c.get('new_this_run', 0)} deepcuts+={c.get('deepcuts_this_run', 0)} "
          f"fresh={c.get('fresh', 0)} library={c.get('deepcuts', 0)} "
          f"llm_used={','.join((meta.get('llm') or {}).get('used', [])) or '-'} "
          f"failed_sources={','.join(bad) or '-'} note={meta.get('note') or '-'}")
    for name, reason in ((meta.get("llm") or {}).get("exhausted") or {}).items():
        print(f"  model {name}: {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
