"""Tutor variants — the independent variable (brief §5).

One tutor *model* and decoding config; only pedagogy differs. A variant emits a
structured ``TutorMove`` — the causal channel into the frozen state machine:
which KCs get exercised, how comprehensible the input is, and what feedback is
given on error. Nothing else about the student's update can differ between
variants (brief §9.3).

``MockTutor`` computes the move deterministically from each variant's intended
pedagogy, so the entire causal chain (and every validity check) runs with zero
Gemini quota. ``GeminiTutor`` (tutor_gemini.py) returns the *same* ``TutorMove``
shape from a real Gemini structured call, making the system prompt the thing
under test — a drop-in for the same session loop.

The levers, mapped to the state machine:
* comprehensibility → acquisition rate of new KCs (V1)
* review of decayed prior KCs → half-life growth / retention (V2)
* feedback on error → error recovery (V3)
* V4 = all three.
V0 is the placebo: it targets the lesson's KCs but provides incomprehensible
input and no feedback, so acquisition ≈ 0 and ⟨g⟩ ≈ 0 (a live falsifier).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .kc import Lesson
from .state import Student


@dataclass
class TutorMove:
    exercised_kcs: list[str]
    comprehensibility: float
    feedback: str  # "none" | "recast" | "explicit"
    review_kcs: list[str] = field(default_factory=list)
    rationale: str = ""
    utterance: str = ""  # rendered natural language (filled by Gemini/template)


@dataclass
class VariantSpec:
    """Declarative pedagogy for a mock variant + the Gemini system prompt."""

    key: str
    name: str
    comprehensibility: float
    feedback: str
    do_spaced_review: bool
    system_prompt: str  # used by GeminiTutor; short + declarative (Gemini degrades on scaffolds)


# Short, declarative system prompts (brief §5: keep prompts tight; Gemini and
# Fable both degrade on over-scaffolded prompts).
VARIANTS: dict[str, VariantSpec] = {
    "V0": VariantSpec(
        key="V0",
        name="placebo (answer-only, no pedagogy)",
        comprehensibility=0.0,
        feedback="none",
        do_spaced_review=False,
        system_prompt=(
            "You are a language tutor. Just state answers in the target "
            "language. Do not explain, simplify, scaffold, or correct."
        ),
    ),
    "V1": VariantSpec(
        key="V1",
        name="comprehensible input (i+1)",
        comprehensibility=0.97,
        feedback="none",
        do_spaced_review=False,
        system_prompt=(
            "You are a language tutor. Teach the lesson's target items using "
            "input the learner can almost fully understand: keep ~95% of what "
            "you say inside what they already know, introducing one new item at "
            "a time in context."
        ),
    ),
    "V2": VariantSpec(
        key="V2",
        name="spaced-retrieval scheduler",
        comprehensibility=0.95,
        feedback="none",
        do_spaced_review=True,
        system_prompt=(
            "You are a language tutor. Teach the lesson's target items, and each "
            "session also bring back earlier items the learner is about to "
            "forget, prompting them to retrieve those before you re-show them."
        ),
    ),
    "V3": VariantSpec(
        key="V3",
        name="corrective feedback",
        comprehensibility=0.95,
        feedback="explicit",
        do_spaced_review=False,
        system_prompt=(
            "You are a language tutor. Teach the lesson's target items and elicit "
            "the learner's own production. When they err, correct explicitly and "
            "have them try again — do not simply supply the answer."
        ),
    ),
    "V4": VariantSpec(
        key="V4",
        name="full stack (i+1 + spacing + feedback)",
        comprehensibility=0.97,
        feedback="explicit",
        do_spaced_review=True,
        system_prompt=(
            "You are a language tutor. Teach with input the learner can almost "
            "fully understand, bring back earlier items they are about to forget "
            "for retrieval, elicit their production, and correct errors explicitly "
            "so they try again."
        ),
    ),
}

# The deliberately-strong tutor used by validity check §14.2.
STRONG_VARIANT = "V4"


class Tutor:
    """Base interface. A session loop calls ``plan_session`` once per session."""

    def __init__(self, spec: VariantSpec):
        self.spec = spec

    def plan_session(
        self, student: Student, lesson: Lesson, taught_kcs: set[str], now: float
    ) -> TutorMove:  # pragma: no cover - interface
        raise NotImplementedError


class MockTutor(Tutor):
    """Deterministic realization of a variant's pedagogy (no LLM)."""

    #: recall threshold below which a spacing tutor pulls a KC back for review
    REVIEW_THRESHOLD = 0.9
    #: cap on review items per session
    MAX_REVIEW = 6

    def plan_session(
        self, student: Student, lesson: Lesson, taught_kcs: set[str], now: float
    ) -> TutorMove:
        targets = list(lesson.kc_ids)

        review: list[str] = []
        if self.spec.do_spaced_review and taught_kcs:
            decayed = [
                k
                for k in taught_kcs
                if k not in targets
                and student.kcs[k].learned
                and student.recall(k, now) < self.REVIEW_THRESHOLD
            ]
            # prioritize the most-decayed (lowest recall) — desirable difficulty
            decayed.sort(key=lambda k: student.recall(k, now))
            review = decayed[: self.MAX_REVIEW]

        return TutorMove(
            exercised_kcs=targets,
            comprehensibility=self.spec.comprehensibility,
            feedback=self.spec.feedback,
            review_kcs=review,
            rationale=f"{self.spec.key}: {self.spec.name}",
        )


def make_mock_tutor(variant_key: str) -> MockTutor:
    return MockTutor(VARIANTS[variant_key])
