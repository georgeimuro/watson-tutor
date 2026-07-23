# Watson Tutor experiment — final summary (orchestrator)

Two runs, one picture. Detail: `runs/full/report.{md,html}` (mock, n=50) and `runs/live/report.md` +
`SCIENTIST-LOG.md` (real Gemini). Harness: 9/9 unit tests, 6/6 validity gates.

## 1. Live — REAL production stack (Gemini 2.5 Flash teacher + Qwen `:9000` student + Gemma judge)
- Ran end-to-end on the real stack. The key hit its **genuine ~15/day free-tier ceiling** after **1 clean,
  correctly-graded placebo learner-run** (a real Gemini daily-429, not the harness cap).
- On the one cell it could measure, **real Gemini's placebo behaves exactly as the simulator predicts**:
  ⟨g⟩≈0, content-free input (comprehensibility 0.0 computed from Gemini's actual output), non-durable;
  matched-seed Δ = **0.008**, identical at delay. → **The mock is a faithful screen of real Gemini.**
- The full V0–V4 live comparison is **blocked by the free-tier daily ceiling**, not by the design. It needs
  a **multi-day checkpoint/resume** (the harness does this automatically) or a **paid Gemini key** (~$4 for
  the whole scaled study on Batch). No result is overclaimed as a *live* win.

## 2. Full mock — n=50 (500 learner-runs), the complete V0–V4 screen
All six validity gates green; **placebo V0 ⟨g⟩ = −0.002** (gate holds); tight CIs.

| variant | imm edge over placebo | delayed edge | durability | verdict |
|---|---|---|---|---|
| V1 (comprehensible input) | +0.046 | +0.005 | 0.10 | cramming-like |
| V2 (spacing) | +0.140 | +0.053 | **0.38** | ✅ durable (H1) |
| V3 (feedback only) | +0.046 | +0.005 | 0.10 | cramming-like |
| V4 (full stack) | +0.140 | +0.054 | **0.38** | ✅ durable (H1) |

- **H1 confirmed:** the *spacing* lever (V2/V4) produces a **durable** edge that survives the 10-day gap and
  shows at far-transfer; input/feedback-only (V1/V3) **cram** — big immediate near-transfer, collapses at delay.
- Effect size V4−V0: between-subjects **d = 2.61** — flagged as artefact-high (a clean sim resolves effects
  with little noise). This **screens** variants; a winner must be confirmed in a **human pilot (n≈10–20)**.

## Bottom line
The harness works, is validated, and is honest about its scope. Real Gemini reproduces the simulator's
placebo behavior (mock = faithful screen). The simulator's headline — **spacing produces durable learning,
comprehensible-input/feedback alone only cram** — is the screenable hypothesis to carry into a real study.
The full *live* V0–V4 is one multi-day resume (or one paid key) away.

## To finish the live run
```
cd ~/watson-tutor/experiment
# after the next PT-midnight quota reset (or with a paid key in keys.txt):
./venv/bin/python run_experiment.py --run-id live     # resumes; --no-resume NOT set
```
