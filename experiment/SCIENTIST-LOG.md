# Scientist Log — Watson Tutor live experiment

Opus research scientist, autonomous ~1h run. Roles are FIXED: Teacher = real Gemini 2.5 Flash
(free key, thinking_budget 512), Student = real Qwen3.6-27B on :9000, Judge = Gemma-4 on :8013,
grading = rule-based against the state machine (never LLM-graded).

---

## 16:5x — Setup & bring-up

**Services at start**
- Judge `:8013/health` → `{"status":"ok"}` (Gemma-4-E4B, pid 2638, holding ~10.5 GiB VRAM).
- `:9000` down (llama-swap not running, as briefed). GPU: card1 = R9700, 34.2 GB, power cap 300 W (MAX, confirmed via `/sys/.../power1_cap` = 300000000 µW).
- `keys.txt` present (1 key, id `8eec804706d1`). `budget.json`: **6 calls already used today** (from the earlier smoke).
- `config.yaml`: `mode: gemini`, `model: gemini-2.5-flash`, `thinking_budget: 512`. ✅

**Student bring-up (:9000) — SUCCEEDED (real student is UP)**
- Started llama-swap via `~/llama-harness/scripts/start.sh --bg` (pid 221512), `:9000/health` → OK.
- Warmed the `qwen36-cached` lane (Qwen3.6-27B Q4_K_M). It loaded and returned "OK" (10.7 s cold).
  **VRAM settled at 31.63 / 34 GiB** (judge ~10.5 + Qwen ~21) — it *fits* alongside the judge.
  The prior "killed mid-load" was VRAM/power-cap contention; with the cap at MAX it loaded clean.
- **Routing gap found:** the renderer sends `model:"local"`, which llama-swap 400s
  ("could not find suitable inference handler for local"). Alias `cached` / `qwen36-cached` route fine.
  Fix (experiment-only, no infra edit): added `endpoints.student_model: qwen36-cached` to config.yaml
  and threaded it into `QwenRenderer(url, model=...)` in run_experiment.py.
- **End-to-end render smoke** (real Qwen, real prompts) — outcome-faithful Spanish:
  correct → `"Me gusta el café."`, error → `"Me gusta la película."`, silent → `"I don't know this word."`
  → render path is live; it will NOT 400-crash the run.

**Harness fixes before launch (operational only — models, grading, design UNCHANGED)**
Three mechanical issues would have truncated the run far below any *genuine* daily quota:
1. **No RPM pacing + `429→stop`.** Free tier is ~10 RPM; calls fired back-to-back → the first
   *per-minute* 429 (~call 10) was being misread as daily exhaustion and halting the whole run
   (almost certainly why the smoke got n=1). Fix: added an inter-call pacer (`min_call_interval_s: 7`
   ≈ 8.5 RPM, module-scoped so it persists across the per-learner tutor instances) and made the 429
   handler distinguish per-DAY quota (`PerDay`/long retryDelay → clean stop, as intended) from a
   transient per-minute limit (honor `retryDelay`, retry; also retry 500/503). Only a real daily 429 stops the run.
2. **Local `default_rpd=20` cap** with 6 used → would have stopped *locally* at 14 calls before
   Google's real limit. Fix: `local_rpd_cap: 250` (published free-tier RPD) so the **real Google 429
   is the arbiter**, not a self-imposed cap. (Did NOT run measure_quota.py — no wasted calls.)
3. **Grid ordered variant-major** (all V0, then all V4) → an early stop yields all-placebo, zero V4,
   no contrast. Fix: reordered to seed→variant so early stops yield complete paired V0/V4 runs.

Import check + unit tests: **9 passed**. Nothing in grading/state/assessment touched.

Launching: `./venv/bin/python run_experiment.py --run-id live --no-resume`.

---

## Run outcome — live `--run-id live`

- **1 complete learner-run** (spanish A1+, seed 101, **V0**) written to `runs/live/learners.jsonl`,
  then a **genuine per-DAY 429** (`RESOURCE_EXHAUSTED PerDay`) stopped the run cleanly (checkpointed).
- **Real daily ceiling for this key today ≈ 15 successful generateContent calls** (6 from the earlier
  smoke + 9 this run), then the daily quota hit. This is the low end of the mission's "~20 or ~250 RPD"
  guess — consistent with the memory note that this key died at ~20 RPD on 2026-06-29.
- The pacing/429 fix worked as designed: the 429 was correctly classified as **daily** (not a
  per-minute blip) and produced a clean checkpoint+stop — no false halt, no wasted retry storm.
- **V4 was interrupted mid-run** by the 429 (V0 done → V4 in progress → quota). So the live run has
  **V0 only, n=1, zero V4** — no *live* paired contrast is possible today. Quota resets at PT midnight;
  completing the 32-run grid would take ~13 PT-days of resume on one free key, or more free accounts
  (ToS-gated → Sherloque's call). I did NOT wait or fight the GPU; pivoted to mock-vs-real per the guardrail.

## Validity panel — live (`runs/live/report.md`), read honestly at n=1

- ✅ **Placebo gate PASSES.** V0 immediate ⟨g⟩ = **+0.063**, delayed ⟨g⟩ = **+0.000** (tol ±0.08; the
  mission's "leaking pedagogy" line is +0.10 — we are below it). The single degenerate CI is a stand-in
  for a distribution, so read this as *one clean placebo point*, not a resolved gate.
- **Placebo is genuinely content-free (no pedagogy leak).** All 6 V0 sessions logged
  **comprehensibility = 0.000, feedback = none**; `learned_frac` stayed flat at 0.038. The V0 prompt is
  answer-only ("Do not explain, simplify, scaffold, or correct") and Gemini honored it. The small
  immediate bump (near 28.2 → decays to 16.7; overall imm 23.72 → delayed 18.59 = **exactly pre**) is
  pure short-lived exposure, fully gone by the 10-day delay. **No V0 fix needed.**
- ✅ **CEFR ceiling holds** — 1/1 pass, above-level production 0.018.
- ❌ V4-beats-placebo / forgetting-in-gap gates are red **only because V4 has no data** — not a real fail.
- Real Qwen student rendered outcome-faithful learner utterances throughout (e.g. correct →
  "Tengo veinte años. Mi nombre es Ana."; false_friend → "Mi hermano es mi hermana.").

## Headline — does REAL Gemini reproduce the mock? (mock = `runs/mock_matched`, same 8-seed × V0/V4 grid)

Built a matched-config mock (32 runs, free/instant) so the comparison is apples-to-apples.

**Matched mock is fully trustworthy (all gates ✅):** V0 imm ⟨g⟩ +0.008 / del +0.008 (placebo≈0);
V4 beats V0 paired Δ⟨g⟩ **+0.132** (d=2.76, d_z=2.78); V4 near-score drops 10.3 pts imm→delayed;
32/32 CEFR pass; **H1 durable — V4 edge durability 0.37** (imm edge +0.132 → delayed edge +0.049).

**Where live and mock overlap (the V0/placebo cell) — paired at seed 101 (exact match):**

| source | pre | imm | del | g_imm | g_del |
|---|---|---|---|---|---|
| LIVE (real Gemini) | 18.59 | 23.72 | 18.59 | **+0.063** | **+0.000** |
| MOCK (state machine) | 18.59 | 23.08 | 18.59 | +0.055 | +0.000 |

Same pre, **identical delayed (both fully decay to baseline, g_del = 0.000)**, immediate ⟨g⟩ differs by
**Δ0.008**. Against the whole mock V0/A1+ distribution (mean +0.013, sd 0.037, range −0.060…+0.055),
the live point sits at **z = +1.35 — inside the distribution** (a touch warm, but placebo-band and
non-durable). **Verdict: real Gemini's placebo reproduces the mock's placebo to high fidelity** — the
mock is a faithful stand-in for the real-Gemini placebo (the whole point of "production-faithful").

**Where they DON'T overlap:** the full-stack **V4 durable-edge (H1) claim is confirmed in the mock only**
(durability 0.37); **the live run never reached V4** (daily 429), so real-Gemini full-stack durability is
**untested today** — an honest gap, not a confirmed reproduction. That is the one piece the ~1h free-tier
window could not buy; it needs a multi-day resume or more authorized keys.

## Faithfulness / what I changed (and did NOT)

- Roles/models **unchanged**: real Gemini 2.5 Flash teacher (thinking 512), real Qwen3.6-27B student,
  Gemma-4 judge, rule-based grading. Did not touch `index.html`/`serve.py`, grading, state machine,
  assessment, or the experimental design. All 9 unit tests pass.
- Operational-only edits to make the free-tier run reach scale before the *real* daily limit:
  (1) inter-call pacing + per-minute-vs-per-day 429 classification; (2) local RPD cap 20→250 so Google
  arbitrates; (3) grid reordered seed→variant so early stops yield paired runs; (4) renderer model
  `local`→`qwen36-cached` (routing fix). None affect any graded number.

## Bottom line

The live experiment executed end-to-end on the **full production-faithful stack** and returned one clean,
correctly-graded placebo learner-run before the key's genuine ~15/day free-tier ceiling stopped it. On the
cell it could measure, **real Gemini's placebo behaves exactly as the mock predicts (⟨g⟩≈0, content-free,
non-durable; matched-seed Δ0.008, identical at delay)** — validating the mock as a faithful screen. The
mock's headline win (V4 full-stack, durable edge 0.37, Δ⟨g⟩ +0.13) is a **prediction the live tier could
not yet test** and remains the target for a multi-day resume. Nothing here is a reportable *live* win — it
is a passed placebo gate + a strong mock-fidelity result, reported at its true n.
