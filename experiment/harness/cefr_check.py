"""CEFR manipulation check (brief §4.4, §14.4).

The competence paradox (RESEARCH-BACKING §1.3): LLM "beginners" leak native-like
grammar, so an A1 student silently behaves like B2 and inflates every tutor's
apparent gains. The guard is to verify the *un-tutored* student produces at its
target level and no higher.

Two layers:

* **Code proxy (runs now, LLM-free).** The renderer can only verbalize KCs the
  state marks accessible. So we check the state directly: what fraction of
  *above-level* KCs can the student produce? For a well-formed A1 student this is
  ~0 (bounded by the tiny unknown prior + guessing). If it leaks up-level, the
  ceiling/error-injection is broken.
* **Online classifier (seam, needs :9000).** Once the renderer is up, classify a
  sample of rendered utterances with the cross-family judge (Gemma :8013) and
  confirm they read at the target level. Gated because rendering needs :9000.
"""

from __future__ import annotations

from dataclasses import dataclass

from .kc import CEFR_ORDER, Inventory, cefr_rank
from .state import Student


@dataclass
class ManipCheck:
    target_level: str
    per_level_production: dict[str, float]  # level → fraction of its KCs producible
    above_level_production: float  # fraction of above-target KCs producible
    at_level_production: float
    passed: bool


def manipulation_check(
    student: Student,
    inv: Inventory,
    now: float,
    above_threshold: float = 0.15,
) -> ManipCheck:
    """Does the student stay at its CEFR ceiling? Code proxy, deterministic."""
    accessible = set(student.accessible_kcs(now))
    srank = cefr_rank(student.profile.level)

    per_level: dict[str, float] = {}
    for lvl in CEFR_ORDER:
        kcs = inv.kcs_at_level(lvl)
        if not kcs:
            continue
        per_level[lvl] = sum(k in accessible for k in kcs) / len(kcs)

    above = inv.kcs_above(student.profile.level)
    above_frac = (sum(k in accessible for k in above) / len(above)) if above else 0.0
    at = per_level.get(student.profile.level, 0.0)

    passed = above_frac <= above_threshold
    return ManipCheck(student.profile.level, per_level, above_frac, at, passed)
