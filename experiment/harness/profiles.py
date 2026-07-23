"""Per-student profiles: CEFR level, L1, error repertoire, traits, seed.

A defensible profile (RESEARCH-BACKING §3.1) is more than a persona string. It
fixes the ceiling (CEFR level), the transfer/interlanguage error tendencies
(L1-dependent), a trait/affective modifier on effective learning rate (Krashen
affective filter proxy), and a fixed RNG seed so the *same* student runs through
every tutor variant (paired design, brief §9.1).

Error repertoires are seeded from attested English-L1 interlanguage patterns for
Spanish; other L1s fall back to a generic table until their patterns are added.
Injecting level-appropriate errors is mandatory (Wu et al. *Embracing
Imperfection*) — without it the renderer reverts to near-expert output and every
variant "passes" (ceiling effect kills discrimination).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .rng import Streams

# Attested interlanguage error types by L1 → target, per KC kind, with weights.
# Weights are relative base rates, not probabilities (normalized at draw time).
ERROR_REPERTOIRES: dict[tuple[str, str], dict[str, list[tuple[str, float]]]] = {
    ("english", "spanish"): {
        "grammar": [
            ("ser_estar_confusion", 3.0),
            ("gender_agreement", 3.0),
            ("verb_overregularization", 2.5),
            ("article_omission", 1.5),
            ("subjunctive_avoidance", 1.5),
            ("english_word_order", 1.0),
        ],
        "vocab": [
            ("false_friend", 2.0),  # embarazada≠embarrassed, éxito≠exit
            ("anglicism", 1.5),
            ("wrong_lexical_choice", 2.5),
            ("omission", 1.5),
        ],
    },
}

_GENERIC = {
    "grammar": [("agreement_error", 2.0), ("tense_error", 2.0), ("word_order", 1.0)],
    "vocab": [("wrong_lexical_choice", 2.0), ("omission", 1.5)],
}


@dataclass
class StudentProfile:
    student_id: str
    seed: int
    language: str
    tier: str
    level: str  # CEFR ceiling
    l1: str
    affective_filter: float  # trait × Krashen affective proxy (multiplier on P(T))
    repertoire: dict[str, list[tuple[str, float]]] = field(default_factory=dict)

    def sample_error(self, kc_id: str, kind: str, rng) -> str:
        table = self.repertoire.get(kind) or _GENERIC.get(kind) or [("error", 1.0)]
        types = [t for t, _ in table]
        weights = [w for _, w in table]
        total = sum(weights)
        u = rng.random() * total
        acc = 0.0
        for t, w in zip(types, weights):
            acc += w
            if u <= acc:
                return t
        return types[-1]


def build_cohort(
    language: str,
    tier: str,
    level: str,
    l1: str,
    seeds: list[int],
    affective_range: tuple[float, float] = (0.8, 1.1),
) -> list[StudentProfile]:
    """One profile per seed for a (language, tier, level, L1) cell.

    The affective/trait modifier is drawn deterministically from the seed, so it
    is identical across tutor variants (paired) yet varies across the cohort."""
    rep = ERROR_REPERTOIRES.get((l1, language), _GENERIC)
    lo, hi = affective_range
    cohort = []
    for s in seeds:
        aff = float(lo + (hi - lo) * Streams(s).fresh("profile").random())
        cohort.append(
            StudentProfile(
                student_id=f"{language}-{tier}-{level}-{l1}-s{s}",
                seed=s,
                language=language,
                tier=tier,
                level=level,
                l1=l1,
                affective_filter=aff,
                repertoire=rep,
            )
        )
    return cohort
