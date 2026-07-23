#!/usr/bin/env python3
"""Run the experiment: paired cohort × variant × seed grid (brief §6, §9, §13).

Milestone-1 default is fully offline (MockTutor): it produces real gain curves
and a real validity panel with zero Gemini quota and no :9000. Live mode swaps in
GeminiTutor + the Qwen renderer; on daily-quota exhaustion it checkpoints and
stops cleanly so a later run resumes across the PT-midnight reset.

Paired design: the SAME seed builds the SAME initial student under every variant
(the initial state depends only on the seed, not the variant), so differences are
attributable to the tutor.

Usage:
    python run_experiment.py                     # offline slice from config.yaml
    python run_experiment.py --mode gemini       # live tutor (needs keys.txt + :9000)
    python run_experiment.py --run-id slice --no-resume
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from harness.assessment import build_item_bank
from harness.config import Config, load_config
from harness.kc import load_inventory
from harness.profiles import build_cohort
from harness.session import LearnerResult, run_learner
from harness.tutor import VARIANTS, make_mock_tutor


def _record(res: LearnerResult) -> dict:
    return {
        "profile_id": res.profile_id,
        "seed": res.seed,
        "variant": res.variant,
        "content_level": res.content_level,
        "boss": {
            ph: {"near": b.near_score, "far": b.far_score, "overall": b.overall_score}
            for ph, b in res.boss.items()
        },
        "manip": {
            "target_level": res.manip.target_level,
            "above_level_production": res.manip.above_level_production,
            "at_level_production": res.manip.at_level_production,
            "passed": res.manip.passed,
            "per_level_production": res.manip.per_level_production,
        },
        "trajectory": [
            {
                "session": s.session_idx,
                "lesson": s.lesson_id,
                "n_exercised": len(s.exercised),
                "n_review": len(s.review),
                "comprehensibility": s.comprehensibility,
                "feedback": s.feedback,
                "now": s.now,
                "mean_recall_kcset": s.mean_recall_kcset,
                "learned_frac_kcset": s.learned_frac_kcset,
                "utterances": s.utterances,
            }
            for s in res.sessions
        ],
        "final_state": res.final_state,
    }


def _make_tutor(mode: str, variant_key: str, cfg: Config, inv):
    if mode == "mock":
        return make_mock_tutor(variant_key)
    if mode == "gemini":
        from harness.keypool import KeyPool
        from harness.tutor_gemini import GeminiTutor

        tcfg = cfg.tutor
        pool = KeyPool(
            cfg.config_dir / tcfg.get("key_pool_file", "keys.txt"),
            cfg.config_dir / tcfg.get("measured_rpd_file", "budget.json"),
            default_rpd=int(tcfg.get("local_rpd_cap", 250)),
        )
        return GeminiTutor(
            VARIANTS[variant_key], inv, pool,
            model=tcfg.get("model", "gemini-3-flash"),
            max_output_tokens=tcfg.get("max_output_tokens", 512),
            thinking_budget=tcfg.get("thinking_budget", 0),
            cache=tcfg.get("cache_tutor_calls", True),
            min_call_interval=float(tcfg.get("min_call_interval_s", 7.0)),
        )
    raise ValueError(f"unknown tutor mode {mode!r}")


def _make_renderer(cfg: Config):
    from harness.renderer import QwenRenderer

    url = cfg.endpoints.get("student_renderer", "http://localhost:9000/v1")
    r = QwenRenderer(url)
    if not r.health():
        print(f"FATAL: student renderer at {url} is DOWN (Sip Mode?). "
              "Turn Sip off / bring :9000 up, or run with render_students:false.",
              file=sys.stderr)
        raise SystemExit(3)
    return r


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--run-id", default="slice")
    ap.add_argument("--mode", choices=["mock", "gemini"], default=None,
                    help="override tutor.mode from config")
    ap.add_argument("--no-resume", action="store_true")
    ap.add_argument("--limit", type=int, default=None, help="cap learner-runs (debug)")
    args = ap.parse_args()

    cfg = load_config(args.config)
    mode = args.mode or cfg.tutor.get("mode", "mock")
    inv = load_inventory(cfg.resolved_lessons_path(), cfg.language, cfg.tier)

    out_dir = cfg.config_dir / cfg.run.get("out_dir", "runs") / args.run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    learners_path = out_dir / "learners.jsonl"

    # manifest / config snapshot
    (out_dir / "manifest.json").write_text(json.dumps({
        "run_id": args.run_id, "mode": mode, "language": cfg.language, "tier": cfg.tier,
        "cohorts": [asdict(c) for c in cfg.cohorts], "variants": cfg.tutor_variants,
        "seeds": cfg.seeds, "sessions_per_run": cfg.sessions_per_run,
        "session_gap_days": cfg.session_gap_days, "delayed_gap_days": cfg.delayed_gap_days,
    }, indent=2))

    # resume: skip already-completed (content_level, variant, seed)
    done: set[tuple] = set()
    resume = cfg.run.get("resume", True) and not args.no_resume
    if resume and learners_path.exists():
        for line in learners_path.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                done.add((r["content_level"], r["variant"], r["seed"]))
        print(f"resume: {len(done)} learner-runs already done")

    renderer = None
    if mode != "mock" and cfg.run.get("render_students", False):
        from harness.renderer import QwenRenderer
        url = cfg.endpoints.get("student_renderer", "http://localhost:9000/v1")
        r = QwenRenderer(url, model=cfg.endpoints.get("student_model", "local"))
        if r.health():
            renderer = r
            print(f"renderer {url} UP — rendering REAL Qwen students")
        else:
            print(f"WARN: renderer {url} DOWN — proceeding STATE-ONLY "
                  "(grading is unaffected; dialogue text just won't be rendered)")

    # build the paired grid
    tasks = []
    for cohort in cfg.cohorts:
        cohort_profiles = build_cohort(
            cfg.language, cfg.tier, cohort.init_level, cfg.l1, cfg.seeds
        )
        teach_lessons = [le for le in inv.lessons if le.level == cohort.content_level]
        if not teach_lessons:
            print(f"warn: no lessons at content_level {cohort.content_level}; skipping")
            continue
        kc_set = sorted({k for le in teach_lessons for k in le.kc_ids})
        items = build_item_bank(kc_set, inv, cfg.near_per_kc, cfg.far_per_kc)
        # Interleave variants WITHIN each seed (seed→variant, not variant→seed) so
        # an early quota stop still yields complete paired V0/V4 runs at matched
        # seeds — the paired contrast needs both, not all-placebo-then-nothing.
        for profile in cohort_profiles:
            for variant in cfg.tutor_variants:
                tasks.append((cohort, profile, teach_lessons, items, kc_set, variant))

    ran = 0
    with learners_path.open("a") as fh:
        for cohort, profile, teach_lessons, items, kc_set, variant in tasks:
            key = (cohort.content_level, variant, profile.seed)
            if key in done:
                continue
            if args.limit is not None and ran >= args.limit:
                break
            tutor = _make_tutor(mode, variant, cfg, inv)
            try:
                res = run_learner(
                    profile, inv, cfg.state_params, tutor, teach_lessons, items, kc_set,
                    content_level=cohort.content_level,
                    sessions_per_run=cfg.sessions_per_run,
                    session_gap_days=cfg.session_gap_days,
                    delayed_gap_days=cfg.delayed_gap_days,
                    renderer=renderer,
                )
            except Exception as e:  # quota exhaustion or transport error
                from harness.keypool import KeyExhausted
                if isinstance(e, KeyExhausted):
                    print(f"\nquota exhausted for the PT day: {e}\n"
                          "checkpointed; re-run after the next PT-midnight reset.")
                    return 0
                raise
            fh.write(json.dumps(_record(res)) + "\n")
            fh.flush()
            ran += 1
            print(f"  ran {profile.student_id} / {variant} "
                  f"[{cohort.content_level}]  ({ran} new)")

    print(f"\ndone: {ran} new learner-runs → {learners_path}")

    # build the report
    from report import build_report
    rpt = build_report(out_dir, cfg)
    print(f"report → {rpt}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
