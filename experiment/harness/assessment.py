"""Boss battles: held-out assessment scored against the ground-truth state.

The test never reads self-report or free-chat vibes (RESEARCH-BACKING §4.1). It
draws items from the KC inventory and generates the student's answer via the
same state-sampling mechanism as a teaching turn, so it reads *true* mastery
through the slip/guess veil — exactly like a real test. Because correctness is a
deterministic function of (logged state, item, item-keyed RNG), grading is
rule-based and reproducible (brief §9.8, §14.5): no LLM judgment in the graded
path.

* **Held-out.** Items reference KC ids, never the tutor's exercised items; the
  model has no item-level memory, so item memorization is impossible by
  construction.
* **Near vs far transfer** (§7.3). Near = drilled format: tests KC accessibility.
  Far = novel format: additionally requires the KC to be *consolidated* (high
  half-life), so cramming passes near but fails far — the credible signal.
* **IRT-lite difficulty.** Each item carries a difficulty that adds to effective
  slip, giving pre/post a shared difficulty scale without a full 2PL fit.

Assessment RNG is keyed by (student seed, phase, item) but NOT by variant, so a
given item's "luck" is shared across variants and score differences are driven
purely by state differences (a stronger paired comparison).
"""

from __future__ import annotations

from dataclasses import dataclass

from .kc import Inventory
from .state import Student

DIFFICULTY_PENALTY = {"easy": 0.0, "med": 0.05, "hard": 0.12}
_DIFF_CYCLE = ["easy", "med", "hard"]


@dataclass(frozen=True)
class AssessItem:
    item_id: str
    kc_id: str
    difficulty: str
    far_transfer: bool


@dataclass
class ItemResult:
    item_id: str
    kc_id: str
    far_transfer: bool
    correct: bool
    accessible: bool


@dataclass
class BossResult:
    phase: str
    near_score: float  # % correct on near-transfer items
    far_score: float  # % correct on far-transfer items
    overall_score: float
    n_near: int
    n_far: int
    per_item: list[ItemResult]


def build_item_bank(
    kc_ids: list[str],
    inv: Inventory,
    near_per_kc: int = 2,
    far_per_kc: int = 1,
) -> list[AssessItem]:
    """A held-out bank: near + far items per KC, with rotating difficulty."""
    items: list[AssessItem] = []
    for i, kc_id in enumerate(sorted(kc_ids)):
        for j in range(near_per_kc):
            diff = _DIFF_CYCLE[(i + j) % 3]
            items.append(AssessItem(f"{kc_id}#n{j}", kc_id, diff, False))
        for j in range(far_per_kc):
            diff = _DIFF_CYCLE[(i + j + 1) % 3]
            items.append(AssessItem(f"{kc_id}#f{j}", kc_id, diff, True))
    return items


def administer(
    student: Student, items: list[AssessItem], now: float, phase: str
) -> BossResult:
    """Score ``student`` on ``items`` at sim-time ``now``. Deterministic."""
    per_item: list[ItemResult] = []
    near_correct = near_n = far_correct = far_n = 0

    for it in items:
        rng = student.streams.fresh("assess", phase, it.item_id)
        out = student.sample_response(
            it.kc_id,
            now,
            rng,
            far_transfer=it.far_transfer,
            difficulty_penalty=DIFFICULTY_PENALTY[it.difficulty],
            production=True,
        )
        per_item.append(
            ItemResult(it.item_id, it.kc_id, it.far_transfer, out.correct, out.accessible)
        )
        if it.far_transfer:
            far_n += 1
            far_correct += int(out.correct)
        else:
            near_n += 1
            near_correct += int(out.correct)

    near = 100.0 * near_correct / near_n if near_n else 0.0
    far = 100.0 * far_correct / far_n if far_n else 0.0
    total_n = near_n + far_n
    overall = 100.0 * (near_correct + far_correct) / total_n if total_n else 0.0
    return BossResult(phase, near, far, overall, near_n, far_n, per_item)
