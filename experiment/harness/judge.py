"""Cross-family free-text judge — Gemma-4 on :8013 (brief §8, RESEARCH-BACKING §5.3).

Grading is rule-based against ground-truth state almost everywhere (assessment.py),
which sidesteps the LLM-judge problem. This client is the *minor* path used only
where free text must be scored (open production quality) and for the online CEFR
manipulation check. It is deliberately a different model family from both the
tutor (Gemini) and the student renderer (Qwen) to break the self-preference /
circular-evaluation loop; callers present items blind and shuffled.
"""

from __future__ import annotations

import json
import re

import requests

from .kc import CEFR_ORDER


class GemmaJudge:
    def __init__(self, base_url: str, model: str = "gemma-4-E4B-it-Q4_K_M.gguf",
                 timeout: float = 60.0):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def health(self) -> bool:
        root = self.base_url.rsplit("/v1", 1)[0]
        try:
            return requests.get(f"{root}/health", timeout=4).ok
        except requests.RequestException:
            return False

    def _chat(self, system: str, user: str, max_tokens: int = 200) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": max_tokens,
            "temperature": 0.0,
        }
        r = requests.post(
            f"{self.base_url}/chat/completions", json=payload, timeout=self.timeout
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()

    def classify_cefr(self, utterance: str, language: str) -> str:
        """Return the CEFR level a rendered learner utterance reads at."""
        system = (
            "You are a CEFR rater. Given a learner's utterance, output ONLY the "
            "CEFR level it demonstrates, one of: A1, A1+, A2, B1, B1+, B2, C1, C2."
        )
        out = self._chat(system, f"Language: {language}\nUtterance: {utterance}", 12)
        for lvl in sorted(CEFR_ORDER, key=len, reverse=True):
            if lvl.lower() in out.lower():
                return lvl
        return "A1"

    def score_production(self, rubric: str, utterance: str) -> float:
        """Score open production 0–1 against an explicit rubric with anchors."""
        system = (
            "You are a strict grader. Score the utterance against the rubric on a "
            "0.0–1.0 scale. Respond with ONLY JSON: {\"score\": <float>}."
        )
        out = self._chat(system, f"Rubric: {rubric}\nUtterance: {utterance}", 40)
        try:
            m = re.search(r"\{.*\}", out, re.DOTALL)
            return float(json.loads(m.group(0))["score"]) if m else 0.0
        except (ValueError, KeyError, TypeError):
            return 0.0
