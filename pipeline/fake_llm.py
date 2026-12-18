"""A deterministic stand-in for the real LLMs: lets the whole pipeline and app run with no keys."""
from __future__ import annotations

import hashlib

from .textutil import norm_title, trim_words

# Real Wikipedia article titles, so rabbit holes and deep cuts verify against live Wikipedia.
WIKI_POOL = [
    "Transformer (deep learning architecture)", "Attention (machine learning)", "Backpropagation",
    "Reinforcement learning", "Diffusion model", "Mixture of experts", "Large language model",
    "Convolutional neural network", "Gradient descent", "Generative adversarial network",
    "Inverse kinematics", "Simultaneous localization and mapping", "PID controller", "Model predictive control",
    "Kalman filter", "Series elastic actuator", "Strain wave gearing", "Zero moment point", "Imitation learning",
    "MOSFET", "Gallium nitride", "Silicon carbide", "Buck converter", "Vector control (motor)",
    "Brushless DC electric motor", "Phase-locked loop", "Operational amplifier", "FinFET",
    "Extreme ultraviolet lithography", "Field-programmable gate array",
    "Tokamak", "Stellarator", "Lawson criterion", "Inertial confinement fusion", "Plasma (physics)",
    "High-temperature superconductivity", "Magnetic confinement fusion", "ITER", "Divertor", "Nuclear fusion",
    "Orthogonal frequency-division multiplexing", "MIMO", "Shannon–Hartley theorem",
    "Low-density parity-check code", "Polar code (coding theory)", "Beamforming", "Phased array",
    "Optical fiber", "Wavelength-division multiplexing", "Quadrature amplitude modulation",
]


def _h(s: str) -> int:
    return int(hashlib.sha1(s.encode()).hexdigest()[:8], 16)


def _hole(w: str) -> dict:
    return {"title": w, "hook": f"The idea behind {w}", "body": f"A short explainer about {w} would go here.", "wiki": w}


class FakeLLM:
    def __init__(self, triage_batch: int = 50, card_batch: int = 5):
        self.triage_batch = triage_batch
        self.card_batch = card_batch
        self.calls: list[dict] = []

    def report(self) -> dict:
        return {"used": ["fake/fake"], "exhausted": {}}

    def complete_json(self, system: str, payload: dict) -> dict:
        self.calls.append(payload)
        task = payload.get("task")
        if task == "triage":
            return {"scores": [self._score(it, payload.get("topics", [])) for it in payload.get("items", [])]}
        if task == "cards":
            return {"cards": [self._card(it) for it in payload.get("items", [])]}
        if task == "deepcuts":
            return {"cards": self._deepcuts(payload)}
        if task == "rabbit_holes":
            return {"cards": [self._more_holes(c) for c in payload.get("cards", [])]}
        raise ValueError(f"FakeLLM: unknown task {task!r}")

    @staticmethod
    def _score(it: dict, topics: list[str]) -> dict:
        topic = it.get("hint") if it.get("hint") in topics else (topics[0] if topics else "other")
        return {"id": it["id"], "score": 6 + (_h(it["id"]) % 40) / 10, "topic": topic}

    @staticmethod
    def _card(it: dict) -> dict:
        start = _h(it["id"]) % len(WIKI_POOL)
        holes = [WIKI_POOL[(start + k) % len(WIKI_POOL)] for k in range(3)]
        summary = it.get("summary") or it.get("title", "")
        return {
            "id": it["id"],
            "hook": trim_words(it.get("title", "Untitled"), 110),
            "why": trim_words(f"Demo text from the fake LLM. Source says: {summary}", 200),
            "details": trim_words(summary, 600),
            "topic": it.get("topic", "other"),
            "tags": ["demo", it.get("topic", "other"), "fake-llm"],
            "rabbit_holes": [_hole(w) for w in holes],
        }

    @staticmethod
    def _more_holes(c: dict) -> dict:
        avoid = {norm_title(t) for t in c.get("avoid", [])}
        start = _h(c["id"] + "/more") % len(WIKI_POOL)
        pool = [WIKI_POOL[(start + k) % len(WIKI_POOL)] for k in range(len(WIKI_POOL))]
        return {"id": c["id"], "rabbit_holes": [_hole(w) for w in pool if norm_title(w) not in avoid][:3]}

    @staticmethod
    def _deepcuts(payload: dict) -> list[dict]:
        covered = {norm_title(t) for t in payload.get("covered", [])}
        topics = payload.get("topics") or ["other"]
        out = []
        for title in WIKI_POOL:
            if len(out) >= payload.get("n", 0):
                break
            if norm_title(title) in covered:
                continue
            out.append({
                "topic": topics[len(out) % len(topics)], "title": title,
                "hook": f"How {title} actually works",
                "body": f"A deep-cut explainer on {title} from the fake LLM.",
                "wiki": title, "tags": ["demo", "fundamentals"],
            })
        return out
