# Watson Tutor — learning-science experiment harness

Does **prompt-engineering a language tutor** produce *real* long-run learning gains —
measured on held-out assessments, at delay, on transfer — versus a no-pedagogy baseline?

This is a simulation harness that **screens** tutor-prompt variants at scale. It is a separate
Python project from the voice app (`../index.html`); they share only *content* (`../lessons.json`),
not code. The science is grounded in `RESEARCH-BACKING.md` (~30 cited papers) — read that first for
the *why*; this README is the *how*.

## The one non-negotiable idea

**An LLM cannot be the learner.** Prompt-only student sims jump novice→expert, can't un-know, default
to near-expert, are sycophantic, and drift >30% by turn ~10 (RESEARCH-BACKING §1.3). So the student's
knowledge is an **external, code-maintained state machine** that actually updates and decays; the LLM
is only a **renderer** that verbalizes an outcome the code already decided.

```
STUDENT  = external state (BKT learning + HLR forgetting)  ← the source of truth
           + renderer (local Qwen3.6 :9000)                ← surface form only
TUTOR    = Gemini free-tier, one model, prompt VARIANT differs  ← the independent variable
JUDGE    = Gemma-4 :8013 (cross-family)                    ← minor free-text path; grading is rule-based
```

Three model families, deliberately decorrelated, to break LLM-vs-LLM circular scoring. Grading is
**rule-based against ground-truth state** — the tutor never grades its own students.

### The key architectural move

Both LLMs are *renderers*; **all mechanics live in code.** A tutor variant emits a structured
`TutorMove` (which KCs to exercise, how comprehensible the input is, what feedback) — from a
deterministic `MockTutor` (offline, zero quota) or from Gemini (structured JSON, live). The **frozen**
state-machine update rules apply identically to either. That is what lets the entire causal chain and
every validity check run **with zero Gemini quota and no :9000** — and it keeps the Gemini prompt as
the only thing under test when running live.

## Setup

```bash
cd experiment
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
```

`numpy` is the only heavy dep (scipy is intentionally avoided — no py3.14 wheel; the small stats are
in `harness/metrics.py`).

## Run the offline slice (no quota, no :9000)

```bash
./venv/bin/python run_experiment.py --run-id slice --no-resume
```

This runs the full variant ladder (V0 placebo, V1 comprehensible input, V2 spacing, V3 feedback,
V4 full stack) over two Spanish content bands (A1+ / A2), 12 paired seeds, 6 spaced sessions +
pre / immediate / delayed / far-transfer boss battles — 120 learner-runs in a few seconds. Outputs
land in `runs/slice/`:

- `report.md` / `report.html` — validity panel + gain curves (open the HTML for the visual version)
- `learners.jsonl` — full per-run state trajectory + dialogue turns, for audit
- `manifest.json` — the run's config snapshot

Regenerate the report from an existing run without re-simulating:

```bash
./venv/bin/python report.py --run-id slice
```

## Read the report (validity panel first)

The report leads with a **validity panel** — it tells you whether the numbers are trustworthy *before*
you read the win. Every line is a live falsifier:

| gate | what it catches |
|---|---|
| Placebo ⟨g⟩ ≈ 0 | pipeline manufacturing gains |
| Real lever beats placebo | ceiling effect / broken discrimination |
| Forgetting decays in the gap | "retention" being meaningless |
| CEFR ceiling holds | the competence paradox (A1 leaking B2) |
| Grading deterministic | LLM judgment leaking into grading |
| Paired integrity | between-student variance contaminating the comparison |

Primary metric is Hake's **normalized gain ⟨g⟩ = (post − pre) / (100 − pre)**. The H1 signal is
**edge durability**: real learning (spacing) keeps its advantage at delay; cramming (input/feedback
only) collapses. Effect sizes are printed against real ITS anchors (human tutoring d≈0.79,
ITS≈0.42–0.76) — a win **≫** the anchors is a suspected simulation artifact, not a triumph.

Current slice result (offline mock): placebo sits at ⟨g⟩≈0; the spacing variants (V2/V4) are the only
ones with a *durable* edge (durability ≈0.40 vs ≈0.14 for input/feedback-only). That is the intended
H1 discrimination — but see **Scope** below.

## Validity tests

```bash
./venv/bin/python -m pytest tests/ -q          # 9 asserts, all LLM-free
# or, without pytest:
./venv/bin/python tests/test_validity.py
```

## Running live (Gemini tutor + Qwen renderer)

Prerequisites:
1. **`:9000` up** (local Qwen renderer). It's down under Sip Mode; `run_experiment.py` health-checks it
   and fails fast if `render_students: true`. The offline core needs nothing.
2. **Measure the real free-tier ceiling first** — published RPD figures conflict with reality (our key
   died at ~20/day despite the 250/1500 docs). Provision `keys.txt` (one free-account API key per
   line, git-ignored) and:
   ```bash
   ./venv/bin/python measure_quota.py --keys keys.txt --model gemini-3-flash --budget budget.json
   ```
   Everything downstream sizes itself to the **measured** number in `budget.json`.
3. Set `tutor.mode: gemini` in `config.yaml` (or pass `--mode gemini`) and run. On daily-quota
   exhaustion the run **checkpoints and stops cleanly**; re-run after the next PT-midnight reset to
   resume exactly where it stopped.

### Free-tier quota strategy (no paid path)

The tutor is the only metered resource. Scale = **frugal-per-call × multi-day checkpoint/resume ×
multi-account rotation**, all sized to the *measured* ceiling:

- **Frugal:** all token-hungry work is offloaded to the local Qwen renderer (`:9000`) and Gemma judge
  (`:8013`), both free/unmetered. Tutor turns use a short prompt, bounded `max_output_tokens`,
  `thinkingBudget=0`, and are cached by (variant, lesson, student-state hash).
- **Multi-day:** free quota resets at midnight US-Pacific; the run spans days via checkpoint/resume.
- **Multi-account rotation (`KeyPool`):** N *separate* free accounts ≈ N× daily quota.
  ⚠️ **Multiple keys within one account do NOT add quota** (per-account metric). Using multiple
  accounts to bypass free limits **violates Google's ToS** (ban risk) — a **Sherloque-gated** decision;
  the harness just consumes an authorized `keys.txt`.

## Layout

```
harness/
  state.py        BKT learning + HLR forgetting + generative response (the truth)
  kc.py           parse lessons.json → KC inventory + lesson plans
  profiles.py     student profiles + L1 interlanguage error repertoires
  tutor.py        variants V0–V4 + MockTutor (deterministic, offline)
  tutor_gemini.py GeminiTutor — same TutorMove from a live structured call
  renderer.py     Qwen :9000 student renderer (+ TemplateRenderer for offline)
  judge.py        Gemma :8013 cross-family free-text judge + CEFR classifier
  assessment.py   held-out boss battles, near/far transfer, rule-based scoring
  metrics.py      ⟨g⟩, retention, paired + between-subjects d, bootstrap CIs
  session.py      one learner-run over sim-time (pre → spaced sessions → delayed)
  cefr_check.py   CEFR manipulation check (code proxy + online classifier seam)
  keypool.py      free-tier key rotation, daily budget, PT-midnight reset
  config.py       load/validate config.yaml
run_experiment.py paired cohort × variant × seed grid; checkpoint/resume
report.py         validity panel + gain curves → report.md / report.html
measure_quota.py  probe the real per-key daily Gemini ceiling → budget.json
config.yaml       single source of run parameters
tests/            validity asserts (§9/§14), LLM-free
```

## Scope and honest limits

- **This screens; it does not prove.** Simulation is internally valid at best. A winning variant must
  be confirmed in a small human pilot (n≈10–20). Effect sizes are reported against ITS anchors so an
  implausible win reads as a suspected artifact.
- **Between-subjects d runs high** (≈2.5 here) because a clean sim has little measurement noise beyond
  slip/guess — expected, not a triumph. This is exactly why it only screens.
- **V3 (feedback) is a deliberately narrow lever** in the current model: feedback aids error-recovery
  on retrieval of already-learned KCs, not new acquisition, so feedback-alone reads close to V1. A
  fuller model would let corrective feedback boost acquisition of attempted-and-erred KCs — a
  next-step modeling choice, left out to avoid gold-plating the slice.
- **Comprehensibility** in `MockTutor` is the variant's intended level (the manipulation); the live
  `GeminiTutor` computes it from the actual input text (fraction of known content tokens), the brief's
  concrete operationalization.
- Half-life is anchored so a freshly-learned item decays on an Ebbinghaus-shaped curve (~50% by day 1)
  and grows with spaced retrieval; the decay/growth constants are in `config.yaml → state_params`.
