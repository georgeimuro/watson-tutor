"""Live Gemini tutor — the independent variable when running for real (brief §5, §10).

Drop-in for ``MockTutor``: same ``plan_session`` signature, same ``TutorMove``
output, so the session loop is identical. The variant's short system prompt is
the thing under test; Gemini returns a *structured* move (which lesson KCs to
teach, which prior KCs to review, feedback strategy, and the input text it would
say). The frozen state machine then applies the same update rules to whatever
Gemini chose — Gemini never edits the student's update, only its inputs
(brief §9.3).

Quota frugality (the tutor is the only metered resource):
* ``thinkingBudget = 0`` and a bounded ``maxOutputTokens`` (else ~860 thinking
  tokens truncate the JSON).
* Responses cached by (variant, lesson, student-state hash) so identical
  contexts across paired seeds/variants don't re-spend quota.
* Calls per learner-run are counted and logged as a budget metric.

Comprehensibility (V1's lever) is computed from Gemini's actual input text —
the fraction of content tokens whose KC the student currently knows — rather
than self-reported, per the brief's concrete operationalization.
"""

from __future__ import annotations

import hashlib
import json
import re
import time

import requests

from .kc import Inventory, Lesson
from .keypool import KeyExhausted, KeyPool
from .state import Student
from .tutor import Tutor, TutorMove, VariantSpec

GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)

_MOVE_SCHEMA_HINT = (
    'Respond with ONLY JSON: {"teach":[kc_id,...],"review":[kc_id,...],'
    '"feedback":"none|recast|explicit","input_text":"<what you say to the learner>"}'
)

# Free-tier gemini-2.5-flash is rate-limited per MINUTE (~10 RPM) as well as per
# DAY. A new GeminiTutor (and KeyPool) is built per learner-run, so the inter-call
# pacer lives at module scope to persist across them within the one run process.
_LAST_CALL = [0.0]  # monotonic timestamp of the previous Gemini request


def _pace(min_interval: float) -> None:
    if min_interval <= 0:
        return
    dt = time.monotonic() - _LAST_CALL[0]
    if dt < min_interval:
        time.sleep(min_interval - dt)
    _LAST_CALL[0] = time.monotonic()


def _retry_delay_seconds(body: dict) -> float | None:
    """Extract RetryInfo.retryDelay (e.g. '34s') from a Gemini error body, if any."""
    for det in (body.get("error", {}).get("details", []) or []):
        if det.get("@type", "").endswith("RetryInfo"):
            m = re.match(r"(\d+(?:\.\d+)?)s", str(det.get("retryDelay", "")))
            if m:
                return float(m.group(1))
    return None


def _is_daily_quota(body: dict) -> bool:
    """True if a 429 is a per-DAY quota (vs a transient per-minute limit)."""
    blob = json.dumps(body)
    return "PerDay" in blob or "PerProjectPerDay" in blob or "GenerateRequestsPerDay" in blob


def comprehensibility_of(input_text: str, student: Student, inv: Inventory,
                         now: float) -> float:
    """Fraction of content tokens in ``input_text`` whose KC the student knows."""
    known_labels = {
        inv.kcs[k].label.lower()
        for k in student.kcs
        if inv.kcs[k].kind == "vocab" and student.recall(k, now) >= 0.5
    }
    tokens = [t for t in re.findall(r"\w+", input_text.lower()) if len(t) > 1]
    if not tokens:
        return 0.0
    known = sum(1 for t in tokens if t in known_labels)
    return known / len(tokens)


class GeminiTutor(Tutor):
    def __init__(self, spec: VariantSpec, inv: Inventory, pool: KeyPool,
                 model: str, max_output_tokens: int = 512,
                 thinking_budget: int = 0, cache: bool = True,
                 timeout: float = 60.0, min_call_interval: float = 7.0,
                 max_retries: int = 4):
        super().__init__(spec)
        self.inv = inv
        self.pool = pool
        self.model = model
        self.max_output_tokens = max_output_tokens
        self.thinking_budget = thinking_budget
        self.cache_on = cache
        self.timeout = timeout
        self.min_call_interval = min_call_interval
        self.max_retries = max_retries
        self._cache: dict[str, dict] = {}
        self.calls = 0

    # ---- cache key from the causally-relevant state ----------------------

    def _state_hash(self, student: Student, lesson: Lesson, taught: set[str]) -> str:
        relevant = sorted(set(lesson.kc_ids) | taught)
        sig = [
            (k, student.kcs[k].learned, round(student.kcs[k].half_life, 1))
            for k in relevant
        ]
        blob = json.dumps([self.spec.key, lesson.lesson_id, sig])
        return hashlib.blake2b(blob.encode(), digest_size=12).hexdigest()

    # ---- Gemini call -----------------------------------------------------

    def _candidates(self, lesson: Lesson, taught: set[str], student: Student,
                    now: float) -> tuple[list[str], list[str]]:
        teach_c = list(lesson.kc_ids)
        review_c = [
            k for k in sorted(taught)
            if k not in teach_c and student.kcs[k].learned
            and student.recall(k, now) < 0.9
        ][:12]
        return teach_c, review_c

    def _call_gemini(self, system: str, user: str) -> dict:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "maxOutputTokens": self.max_output_tokens,
                "temperature": 0.4,
                "responseMimeType": "application/json",
                "thinkingConfig": {"thinkingBudget": self.thinking_budget},
            },
        }
        url = GEMINI_URL.format(model=self.model)
        for attempt in range(self.max_retries):
            key = self.pool.acquire()
            _pace(self.min_call_interval)
            r = requests.post(url, params={"key": key}, json=body, timeout=self.timeout)
            self.calls += 1
            if r.status_code == 429:
                try:
                    err = r.json()
                except ValueError:
                    err = {}
                # A per-DAY quota is a genuine daily exhaustion → checkpoint & stop.
                # A per-minute limit is transient → honor retryDelay and retry.
                if _is_daily_quota(err):
                    self.pool.mark_exhausted(key)
                    raise KeyExhausted("gemini 429 daily quota (RESOURCE_EXHAUSTED PerDay)")
                delay = _retry_delay_seconds(err) or (self.min_call_interval * (attempt + 2))
                if delay > 90:  # no per-minute limit waits this long → treat as daily
                    self.pool.mark_exhausted(key)
                    raise KeyExhausted("gemini 429 (long retryDelay → treating as daily)")
                time.sleep(min(delay + 1.0, 65.0))
                continue
            if r.status_code in (500, 503) and attempt < self.max_retries - 1:
                time.sleep(self.min_call_interval * (attempt + 1))  # transient server overload
                continue
            r.raise_for_status()
            self.pool.record_success(key)
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            m = re.search(r"\{.*\}", text, re.DOTALL)
            return json.loads(m.group(0)) if m else {}
        # exhausted retries on transient 429/5xx without a daily signal
        raise KeyExhausted("gemini 429/5xx: retries exhausted (rate-limited, not daily)")

    def plan_session(self, student: Student, lesson: Lesson, taught_kcs: set[str],
                     now: float) -> TutorMove:
        chash = self._state_hash(student, lesson, taught_kcs)
        if self.cache_on and chash in self._cache:
            move = self._cache[chash]
        else:
            teach_c, review_c = self._candidates(lesson, taught_kcs, student, now)
            user = (
                f"Lesson: {lesson.title} — {lesson.topic}\n"
                f"Teachable KC ids (id: label): "
                + "; ".join(f"{k}: {self.inv.kcs[k].label}" for k in teach_c)
                + ("\nReview candidates (decaying): " + ", ".join(review_c) if review_c else "")
                + f"\n{_MOVE_SCHEMA_HINT}"
            )
            raw = self._call_gemini(self.spec.system_prompt, user)
            valid = set(teach_c) | set(review_c)
            move = {
                "teach": [k for k in raw.get("teach", teach_c) if k in valid] or teach_c,
                "review": [k for k in raw.get("review", []) if k in set(review_c)],
                "feedback": raw.get("feedback", self.spec.feedback),
                "input_text": raw.get("input_text", ""),
            }
            if self.cache_on:
                self._cache[chash] = move

        comp = comprehensibility_of(move["input_text"], student, self.inv, now) \
            if move["input_text"] else self.spec.comprehensibility
        return TutorMove(
            exercised_kcs=move["teach"],
            comprehensibility=comp,
            feedback=move["feedback"],
            review_kcs=move["review"],
            rationale=f"gemini:{self.spec.key}",
            utterance=move["input_text"],
        )
