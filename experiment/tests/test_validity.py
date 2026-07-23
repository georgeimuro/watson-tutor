"""Validity rig — the asserts that make the gain curves worth anything (§9, §14).

All LLM-free and deterministic: they exercise the state machine, decay, sampling,
scoring, and paired design with zero quota and no :9000. Run:

    ../venv/bin/python -m pytest -q          # if pytest is installed
    ../venv/bin/python tests/test_validity.py  # standalone runner

Each maps to a falsification hook in the brief.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parent
sys.path.insert(0, str(EXP))

from harness.assessment import administer, build_item_bank
from harness.cefr_check import manipulation_check
from harness.kc import load_inventory
from harness.metrics import normalized_gain
from harness.profiles import build_cohort
from harness.session import run_learner
from harness.state import StateParams, Student
from harness.tutor import make_mock_tutor

LESSONS = EXP / ".." / "lessons.json"
SEEDS = [101, 202, 303, 404, 505, 606, 707, 808]
PARAMS = StateParams()


def _inv():
    return load_inventory(LESSONS, "spanish", "beginner")


def _run(variant, content_level, init_level, seeds=SEEDS):
    inv = _inv()
    teach = [le for le in inv.lessons if le.level == content_level]
    kc_set = sorted({k for le in teach for k in le.kc_ids})
    items = build_item_bank(kc_set, inv, 2, 1)
    cohort = build_cohort("spanish", "beginner", init_level, "english", seeds)
    out = []
    for prof in cohort:
        out.append(run_learner(
            prof, inv, PARAMS, make_mock_tutor(variant), teach, items, kc_set,
            content_level=content_level, sessions_per_run=6,
            session_gap_days=[1, 3], delayed_gap_days=10,
        ))
    return out


def _mean_gain(results, phase, key="overall"):
    gs = [normalized_gain(r.boss["pre"].__dict__[f"{key}_score"],
                          r.boss[phase].__dict__[f"{key}_score"]) for r in results]
    return sum(gs) / len(gs)


# ---- §14.1 placebo ≈ 0 -------------------------------------------------------
def test_placebo_near_zero():
    res = _run("V0", "A2", "A1+")
    g_imm = _mean_gain(res, "immediate")
    g_del = _mean_gain(res, "delayed")
    assert abs(g_imm) < 0.08, f"placebo immediate ⟨g⟩={g_imm:+.3f} not ≈0"
    assert abs(g_del) < 0.08, f"placebo delayed ⟨g⟩={g_del:+.3f} not ≈0"


# ---- §14.2 a real lever beats placebo ---------------------------------------
def test_good_tutor_beats_placebo():
    v0 = _run("V0", "A2", "A1+")
    v4 = _run("V4", "A2", "A1+")
    g0 = _mean_gain(v0, "immediate")
    g4 = _mean_gain(v4, "immediate")
    assert g4 > g0 + 0.15, f"V4 ⟨g⟩={g4:+.3f} does not clearly beat V0 ⟨g⟩={g0:+.3f}"


# ---- §14.2b H1: spacing/feedback edge is larger at delay/far than immediate --
def test_h1_delayed_far_advantage():
    v0 = _run("V0", "A2", "A1+")
    v4 = _run("V4", "A2", "A1+")
    imm_edge = _mean_gain(v4, "immediate", "far") - _mean_gain(v0, "immediate", "far")
    del_edge = _mean_gain(v4, "delayed", "far") - _mean_gain(v0, "delayed", "far")
    # the full-stack tutor's far-transfer edge should not collapse at delay
    assert del_edge >= imm_edge - 0.05, (
        f"delayed-far edge {del_edge:+.3f} < immediate-far edge {imm_edge:+.3f}")


# ---- §14.3 forgetting actually decays ---------------------------------------
def test_forgetting_decays():
    inv = _inv()
    prof = build_cohort("spanish", "beginner", "A1+", "english", [101])[0]
    st = Student(prof, inv, PARAMS)
    kc = inv.kcs_at_level("A2")[0]
    rng = st.streams.stream("t")
    for _ in range(60):  # force acquisition
        st.teach(kc, 0.0, 1.0, "none", rng)
        if st.kcs[kc].learned:
            break
    assert st.kcs[kc].learned
    r0 = st.recall(kc, 0.0)
    r10 = st.recall(kc, 10.0)
    assert r10 < r0, f"recall did not decay: {r0:.3f} → {r10:.3f}"
    assert r10 < 0.9 * r0, "decay too small to be meaningful over a 10-day gap"


# ---- §14.4 CEFR manipulation check ------------------------------------------
def test_cefr_ceiling_holds():
    inv = _inv()
    fails = 0
    for prof in build_cohort("spanish", "beginner", "A1+", "english", SEEDS):
        mc = manipulation_check(Student(prof, inv, PARAMS), inv, now=0.0)
        # an A1+ student must not produce A2 content at baseline
        if not mc.passed:
            fails += 1
    assert fails == 0, f"{fails} students leaked above-level production"


# ---- §14.5 grading determinism ----------------------------------------------
def test_grading_deterministic():
    inv = _inv()
    prof = build_cohort("spanish", "beginner", "A1+", "english", [303])[0]
    kc_set = inv.kcs_at_level("A2")
    items = build_item_bank(kc_set, inv, 2, 1)
    st = Student(prof, inv, PARAMS)
    a = administer(st, items, 3.5, "immediate")
    b = administer(st, items, 3.5, "immediate")
    assert a.overall_score == b.overall_score
    assert [x.correct for x in a.per_item] == [x.correct for x in b.per_item]


# ---- §14.6 paired integrity: same seed → identical initial state ------------
def test_paired_integrity():
    inv = _inv()
    prof = build_cohort("spanish", "beginner", "A1+", "english", [404])[0]
    s1 = Student(prof, inv, PARAMS).snapshot()
    # rebuilding the same profile+seed must reproduce the initial state exactly
    prof2 = build_cohort("spanish", "beginner", "A1+", "english", [404])[0]
    s2 = Student(prof2, inv, PARAMS).snapshot()
    assert s1 == s2, "initial state not reproducible from seed (paired design broken)"


# ---- extra: comprehensible input is a real lever (comp=0 → no acquisition) ---
def test_comprehensibility_gates_learning():
    inv = _inv()
    learned0 = learned1 = total = 0
    for prof in build_cohort("spanish", "beginner", "A1+", "english", SEEDS):
        kc = inv.kcs_at_level("A2")[0]
        st0 = Student(prof, inv, PARAMS)
        st1 = Student(prof, inv, PARAMS)
        r0 = st0.streams.stream("c0")
        r1 = st1.streams.stream("c1")
        for _ in range(6):
            st0.teach(kc, 0.0, 0.0, "none", r0)   # incomprehensible
            st1.teach(kc, 0.0, 1.0, "none", r1)   # comprehensible
        learned0 += st0.kcs[kc].learned
        learned1 += st1.kcs[kc].learned
        total += 1
    assert learned0 == 0, f"incomprehensible input still taught {learned0}/{total}"
    assert learned1 > total // 2, f"comprehensible input under-taught: {learned1}/{total}"


# ---- half-life grows with spaced retrieval ----------------------------------
def test_half_life_grows_with_spaced_retrieval():
    inv = _inv()
    prof = build_cohort("spanish", "beginner", "A1+", "english", [505])[0]
    st = Student(prof, inv, PARAMS)
    kc = inv.kcs_at_level("A2")[0]
    rng = st.streams.stream("t")
    for _ in range(60):
        st.teach(kc, 0.0, 1.0, "none", rng)
        if st.kcs[kc].learned:
            break
    h_before = st.kcs[kc].half_life
    now = 0.0
    for _ in range(5):  # spaced retrievals: advance past decay, then review
        now += st.kcs[kc].half_life * 0.7
        st.teach(kc, now, 1.0, "none", rng)
    assert st.kcs[kc].half_life > h_before, "spaced retrieval did not grow half-life"


def _run_all():
    fns = [g for n, g in sorted(globals().items()) if n.startswith("test_")]
    passed = failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS  {fn.__name__}")
            passed += 1
        except AssertionError as e:
            print(f"FAIL  {fn.__name__}: {e}")
            failed += 1
    print(f"\n{passed} passed, {failed} failed")
    return failed


if __name__ == "__main__":
    raise SystemExit(1 if _run_all() else 0)
