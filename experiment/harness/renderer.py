"""Student renderer — verbalizes a pre-decided outcome (brief §4.3).

The renderer is the LLM (local Qwen3.6 on :9000). It controls *surface form
only*; the state (state.py) already decided substance. We re-inject the profile
and the sampled outcome on every call and keep each call stateless, so the
persona/distribution drift that wrecks prompt-only students (>30% by turn ~10)
cannot make the student's level wander (RESEARCH-BACKING §1.3, mitigation §6.5).

The student is blind to the tutor variant (brief §9.4): the variant is never in
this prompt.

``TemplateRenderer`` is an LLM-free stand-in so the render path is exercisable
in tests and while :9000 is down; ``QwenRenderer`` is the live client.
"""

from __future__ import annotations

import requests

from .kc import KC
from .profiles import StudentProfile
from .state import Outcome


class TemplateRenderer:
    """Deterministic, no-LLM renderer for tests / offline logging."""

    def render(self, profile: StudentProfile, kc: KC, outcome: Outcome) -> str:
        if outcome.correct:
            return f"[{profile.level}] uses '{kc.label}' correctly."
        if outcome.error_type:
            return f"[{profile.level}] attempts '{kc.label}' — {outcome.error_type}."
        return f"[{profile.level}] cannot produce '{kc.label}'."


class QwenRenderer:
    """OpenAI-compatible chat client for the local Qwen renderer on :9000."""

    def __init__(self, base_url: str, model: str = "local", timeout: float = 60.0):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def health(self) -> bool:
        root = self.base_url.rsplit("/v1", 1)[0]
        try:
            return requests.get(f"{root}/health", timeout=4).ok
        except requests.RequestException:
            return False

    def render(self, profile: StudentProfile, kc: KC, outcome: Outcome) -> str:
        if outcome.correct:
            result = "you produced it correctly"
        elif outcome.error_type:
            result = f"you made a {outcome.error_type.replace('_', ' ')} error"
        else:
            result = "you could not produce it and stayed silent or guessed"

        system = (
            f"You are a {profile.level} learner of {profile.language} whose first "
            f"language is {profile.l1}. Speak only at or below {profile.level}. "
            "You are given the exact outcome; realize precisely that outcome as a "
            "short learner utterance. Output ONLY the utterance, no explanation."
        )
        user = (
            f"Item: {kc.kind} '{kc.label}'. Outcome: {result}. "
            "Produce the learner utterance now."
        )
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": 80,
            "temperature": 0.7,
        }
        r = requests.post(
            f"{self.base_url}/chat/completions", json=payload, timeout=self.timeout
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()
