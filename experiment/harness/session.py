"""One learner-run over simulated time (brief §6).

pre-test → N teaching sessions spaced on a wall-clock (state decays in the gaps)
→ immediate post → un-taught gap (retention decay) → delayed post + far transfer.

The tutor's move is the only causal input; ``Student.teach`` is the only place
mastery rises, and it rises only for exercised KCs. Between sessions the clock
advances and every item's recall decays via the HLR half-life — that decay is
what makes "long-run gain" a real, measurable quantity rather than a story.

Renderer is optional: when a live renderer (Qwen :9000) is passed, student
utterances are produced for the log and the online CEFR check, but they never
touch the state — the state was already decided in code.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .assessment import AssessItem, BossResult, administer
from .cefr_check import ManipCheck, manipulation_check
from .kc import Inventory, Lesson
from .profiles import StudentProfile
from .state import Outcome, StateParams, Student
from .tutor import Tutor


@dataclass
class SessionLog:
    session_idx: int
    lesson_id: str
    exercised: list[str]
    review: list[str]
    comprehensibility: float
    feedback: str
    now: float
    mean_recall_kcset: float
    learned_frac_kcset: float
    utterances: list[dict] = field(default_factory=list)  # only if rendered


@dataclass
class LearnerResult:
    profile_id: str
    seed: int
    variant: str
    content_level: str
    boss: dict[str, BossResult]  # phase → result
    manip: ManipCheck
    sessions: list[SessionLog]
    final_state: dict


def _kcset_stats(student: Student, kc_ids: list[str], now: float) -> tuple[float, float]:
    if not kc_ids:
        return (0.0, 0.0)
    recalls = [student.recall(k, now) for k in kc_ids]
    learned = [student.kcs[k].learned for k in kc_ids]
    return (sum(recalls) / len(recalls), sum(learned) / len(learned))


def run_learner(
    profile: StudentProfile,
    inv: Inventory,
    params: StateParams,
    tutor: Tutor,
    teach_lessons: list[Lesson],
    items: list[AssessItem],
    kc_set: list[str],
    *,
    content_level: str,
    sessions_per_run: int,
    session_gap_days: list[float],
    delayed_gap_days: float,
    renderer=None,
    render_sample: int = 2,
) -> LearnerResult:
    student = Student(profile, inv, params)

    # baseline manipulation check on the un-tutored student (§14.4)
    manip = manipulation_check(student, inv, now=0.0)

    now = 0.0
    boss: dict[str, BossResult] = {"pre": administer(student, items, now, "pre")}

    taught: set[str] = set()
    logs: list[SessionLog] = []

    for s in range(sessions_per_run):
        lesson = teach_lessons[s % len(teach_lessons)]
        move = tutor.plan_session(student, lesson, taught, now)

        utterances: list[dict] = []
        rng = student.streams.stream("teach", s)

        # optional rendering (does NOT affect state) — sample a few items
        if renderer is not None:
            for kc_id in move.exercised_kcs[:render_sample]:
                r_rng = student.streams.fresh("render", s, kc_id)
                out: Outcome = student.sample_response(
                    kc_id, now, r_rng, production=True
                )
                text = renderer.render(profile, inv.kcs[kc_id], out)
                utterances.append(
                    {"kc": kc_id, "correct": out.correct, "err": out.error_type, "text": text}
                )

        # apply the causal update
        for kc_id in move.exercised_kcs:
            student.teach(kc_id, now, move.comprehensibility, move.feedback, rng)
            taught.add(kc_id)
        for kc_id in move.review_kcs:
            student.teach(kc_id, now, move.comprehensibility, move.feedback, rng)

        mean_recall, learned_frac = _kcset_stats(student, kc_set, now)
        logs.append(
            SessionLog(
                s,
                lesson.lesson_id,
                move.exercised_kcs,
                move.review_kcs,
                move.comprehensibility,
                move.feedback,
                now,
                mean_recall,
                learned_frac,
                utterances,
            )
        )

        now += session_gap_days[s % len(session_gap_days)]

    boss["immediate"] = administer(student, items, now, "immediate")
    now += delayed_gap_days
    boss["delayed"] = administer(student, items, now, "delayed")

    return LearnerResult(
        profile_id=profile.student_id,
        seed=profile.seed,
        variant=tutor.spec.key,
        content_level=content_level,
        boss=boss,
        manip=manip,
        sessions=logs,
        final_state=student.snapshot(),
    )
