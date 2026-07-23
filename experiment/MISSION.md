# Mission — Watson Tutor live experiment (you are the Opus research scientist)

You are running a **production-faithful** learning-science experiment for ~1 hour, autonomously.
The harness is built and the real-Gemini path is already smoke-tested GREEN. Your job: bring up the
real student, run at scale, analyze, iterate. Report honestly — audit every claim against the actual
`runs/<id>/report.md` numbers.

## Fixed roles (do NOT change the model of any role — that's the whole point of "faithful")
- **Teacher** = REAL Gemini 2.5 Flash, free key in `keys.txt`, thinking on (`thinking_budget: 512`,
  held fixed across variants). This is what the real Watson Tutor app uses → results transfer.
- **Student** = REAL Qwen3.6 on `:9000` (renderer). Bring it up (see step 1).
- **Judge** = Gemma-4 on `:8013` (already up). Minor path; grading is mostly rule-based vs ground truth.
- **Grading = rule-based against the code state machine. NEVER let an LLM grade.** (validity §9.7)

## Step 1 — bring up the REAL Qwen student on :9000 (time-box 5 min)
GPU power cap is at MAX (300W, verified) so loading is safe from the power-cap crash. `llama-swap`
is NOT running. Start it (binary `~/.local/bin/llama-swap`, config `~/llama-harness/configs/llama-swap.yaml`);
it proxies `:9000` and autoboots the `qwen36` lane on first request. Consult `~/.claude/projects/-home-sherloque/memory/MEMORY.md`
(search "llama-swap", "autoswap", "9000") for the exact invocation. Verify: `curl :9000/health`, then
warm it with one `/v1/chat/completions`. The last start-attempt got `killed` mid-load (see the log
`~/llama-harness/logs/llama-swap.log`) — if it won't come up healthy in ~5 min, **proceed STATE-ONLY**
(`render_students: false` in `config.yaml`); grading is unaffected. Do NOT fight the GPU for the whole hour,
and do NOT reboot anything if it crashes — stop and log it.

## Step 2 — health-check, then RUN
- Confirm: `curl :8013/health` ok, `keys.txt` present, `config.yaml` has `mode: gemini`.
- Run: `cd ~/watson-tutor/experiment && ./venv/bin/python run_experiment.py --run-id live --no-resume`
  (V0 placebo vs V4 full-stack, 2 cohorts × 8 seeds × 6 sessions ≈ 192 Gemini calls).
- It **checkpoints after every learner-run**. On Gemini **429 (daily quota) it stops cleanly** — that is
  EXPECTED, not a bug (free tier is ~10 RPM, and our key's real daily ceiling is unknown — could be ~20
  or ~250 RPD). Record how many learner-runs completed. Do NOT run `measure_quota.py` (wastes calls).

## Step 3 — analyze `runs/live/report.md` (validity panel FIRST)
- **Placebo gate**: is V0 ⟨g⟩ ≈ 0? If V0 drifts above ~+0.1, the real Gemini placebo prompt is leaking
  pedagogy. Fix: tighten `VARIANTS["V0"].system_prompt` in `harness/tutor.py` (make it even more
  content-free / answer-only), then re-run `--run-id live` (it resumes; delete `runs/live/learners.jsonl`
  only if you changed V0 and need a clean placebo).
- **Does V4 beat V0?** Is the edge durable at delayed / far-transfer (the H1 signal)?
- **Compare to the offline mock** (`runs/slice/report.md`): does REAL Gemini reproduce the mock's
  ordering (placebo≈0, full-stack durable)? That agreement (or divergence) is the headline finding.

## Step 4 — log + stop
Append findings to `SCIENTIST-LOG.md` as you go: what ran, learner-runs completed, Gemini calls used,
the validity-gate results with actual numbers, any V0 fix, and the mock-vs-real comparison. **Stop after
~1 hour or when the daily Gemini quota is exhausted, whichever first**, and write a final summary block.

## Guardrails
- Don't idle/park: if quota exhausts early, switch to the mock-vs-real analysis instead of waiting.
- Don't touch `index.html` / `serve.py` (the voice app). Free Gemini only.
- Grounded progress: never report a gain curve you didn't produce; if a gate fails, say so with numbers.
