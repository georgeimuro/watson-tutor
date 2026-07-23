# Build Brief — Watson Tutor Learning-Science Experiment

**For:** a fresh Claude Fable 5 (`claude-fable-5`) build session.
**Deliverable:** a rigorous simulation harness that tests whether **prompt-engineering a language
tutor produces larger long-run learning gains** than a baseline — replacing the earlier naive
"Qwen-talks-to-Qwen with ad-hoc rules" attempt, which measured narrative plausibility, not learning.

You have everything you need in this repo. Two companion files are the backbone; read them first:

- `experiment/RESEARCH-BACKING.md` — the founded experimental design + ~30 cited papers (SLA,
  knowledge-tracing, psychometrics, LLM-simulation). **This is the source of truth for the science.**
  Every formula and rule below is drawn from it. When in doubt, that document wins.
- `CLAUDE.md` (this repo) — the existing voice app + the "Working with Claude Fable 5" block. Follow
  its Fable guidance.

---

## 0. How to run this build (Fable operating instructions)

- **Effort `high`.** Don't use `xhigh` (token-hungry, often worse). Use `low` for any subagents.
- **Orchestrate; delegate grunt work to local Qwen3.6 on `:9000`** (bulk file reads, data munging,
  large-corpus scans). Your tokens are precious; the local tier is free. NOTE: `:9000` is currently
  **DOWN** (see §9) — if it's still down when you build, do the grunt work yourself but keep the
  delegation seams so it can be offloaded once the lane is up.
- **Don't echo/reproduce your reasoning** in responses (triggers a refusal → silent Opus fallback).
  Think in thinking blocks; report results plainly.
- **When you have enough to act, act.** Don't re-litigate settled decisions or survey options you
  won't pursue; give a recommendation. (Does not apply to thinking blocks.)
- **No gold-plating.** Build the simplest thing that satisfies the validity rig. Don't add features,
  abstractions, or error handling for impossible states; validate only at system boundaries (LLM I/O,
  config load, file writes).
- **Grounded progress.** Before claiming a component works, audit the claim against a real run in this
  session. If the placebo check fails, say so with the numbers. Never report a gain curve you didn't
  actually produce.
- **Pause only for:** a destructive/irreversible action, a real scope change, or a decision only
  Sherloque can make (e.g. "provision/rotate the pool of free Google accounts for the full run?").
  **The tutor runs on FREE-tier Gemini only — no paid Flash.** Design scale to fit the free budget.

---

## 1. Goal, hypothesis, framing

**Question.** Does prompt-engineering the tutor (system-prompt pedagogy) raise *real* long-run
learning gains — measured on held-out assessments, at delay, on transfer — versus a no-pedagogy
baseline?

**Hypothesis (H1).** A pedagogically-designed tutor prompt (comprehensible input + spaced retrieval +
principled corrective feedback) yields higher **normalized gain ⟨g⟩** than a bare tutor, and its
advantage is **larger at delayed retention and far-transfer** than immediately.

**Null / placebo (H0).** A content-free "placebo" tutor produces ⟨g⟩ ≈ 0. If it doesn't, the harness
is manufacturing gains and every result is invalid.

**Framing — this is prompt-SCREENING at scale, not proof.** Simulation is internally valid at best.
The honest scope: use it to *screen* many tutor-prompt variants cheaply, rank them, and generate
hypotheses. The winning variant is later confirmed in a **small human pilot (n≈10–20)**. Do not let
the harness output claim more than "under this simulator, variant X beat control by ⟨g⟩ Δ, and the
effect survived at delay/transfer." State effect sizes against real ITS anchors (see §7) so an
implausibly large win reads as a suspected artifact, not a triumph.

**The one non-negotiable idea (from RESEARCH-BACKING §1–2):** *an LLM cannot be the learner.* Prompt-
only student sims show abrupt novice→expert jumps, can't un-know (competence paradox), default to
near-expert (ceiling effect), are sycophantic ("I understand!" to any tutor), and drift >30% by turn
8–12. So the student's knowledge is an **external, code-maintained state machine** that actually
updates and decays; the LLM is only a **renderer** that produces level-appropriate utterances
*conditioned on that state*. Everything below exists to give the renderer a truth to render.

---

## 2. Where it lives; reuse vs new

**New, separate harness.** Build it in `experiment/` (already created). It is a **Python** simulation
harness — NOT the voice app. Do **not** touch `index.html`, `serve.py`, or the app runtime. The voice
app and this experiment share only *content*, not code. Work on a fresh git branch
(`experiment-harness`) off `master` to stay clear of the app's many in-flight branches.

**Reusable from the existing repo (use these; don't reinvent):**
- `lessons.json` — 60 CEFR-tagged lessons (spanish, arabic, japanese × 2 tiers × 10), levels A1/A1+/A2,
  each with `target_grammar`, `target_vocab`, `topic`, `assessment_targets`, `can_do_targets`,
  `instructions_for_tutor`. **This is your KC inventory + lesson plans + per-lesson assessment
  targets.** Parse it into the KC graph; don't author a new curriculum.
- The **CEFR ladder + tutor personas** in `index.html` (`LANGS`, `CURRICULUM`, `buildLessonPrompt`) —
  reference for level descriptors and tutor voice, if useful. You don't need to import the JS; the
  content in `lessons.json` is enough to start.

**New (the whole harness):** the external student state model, the renderer wiring, the tutor-variant
prompts, the session loop with simulated time + forgetting, the boss-battle assessment engine, the
metrics/validity layer, config, and the report. None of this exists yet.

---

## 3. Architecture

```
                     ┌─────────────────────────────────────────────┐
                     │  SESSION LOOP  (per learner-run, over sim-time)│
                     └─────────────────────────────────────────────┘
      pre-test ──▶ [ session 1 … session N, spaced on a wall-clock ] ──▶ immediate post ──▶ (gap, decay) ──▶ delayed post + far-transfer

  ┌── STUDENT (the "organism") ───────────────────────┐     ┌── TUTOR ─────────────────────────┐
  │  EXTERNAL STATE  (code, the source of truth)      │     │  Gemini Flash, ONE model, fixed   │
  │   • per-KC BKT mastery  {P(L0),P(T),P(S),P(G)}     │◀────│  decoding, prompt VARIANT V0..V4  │
  │   • per-item memory (HLR/FSRS half-life, decays)  │     │  picks KCs to teach, gives input, │
  │   • profile: CEFR level, L1, error repertoire,seed│     │  feedback, elicits production     │
  │  RENDERER  (local Qwen :9000)                     │     └───────────────────────────────────┘
  │   • sample correct/incorrect IN CODE from state   │
  │   • LLM only renders the utterance realizing that │     ┌── ASSESSMENT (boss battles) ──────┐
  └───────────────────────────────────────────────────┘     │  held-out items, scored against    │
                                                             │  GROUND-TRUTH STATE, rule-based    │
  ┌── JUDGE (free-text only) ─────────────────────────┐     │  ⟨g⟩ immediate / delayed / transfer│
  │  cross-family: Gemma-4 on :8013 (NOT Gemini,      │     └───────────────────────────────────┘
  │  NOT Qwen). blind, shuffled. κ vs human subset.   │
  └───────────────────────────────────────────────────┘
```

Three models, three roles, three families — deliberately decorrelated to break LLM-vs-LLM
circularity: **tutor = Gemini** (cloud), **student renderer = Qwen3.6 `:9000`** (local), **free-text
judge = Gemma-4 `:8013`** (local, already running). Grading is mostly rule-based against ground truth,
so the judge is a minor path (see §8).

---

## 4. The simulated student — external state + renderer

This is the heart of the harness. Get it right and everything else follows.

### 4.1 State model (code, never the LLM)

**Per-KC mastery — BKT** (Corbett & Anderson 1995; RESEARCH-BACKING §2.1). For each knowledge
component (KC = a grammar structure or vocabulary item from `lessons.json`), keep four params and a
running posterior:
- `P(L0)` prior known · `P(T)` learn-per-opportunity · `P(S)` slip (knows but errs) · `P(G)` guess
  (doesn't know but correct). Standard BKT has **P(forget)=0** — insufficient here, so forgetting is a
  separate layer (below).
- **Generative use (not inferential):** at response time, for each targeted KC, draw the *observed*
  correctness from the state: `known` sampled from posterior; if known → correct with prob `1−P(S)`;
  if not known → correct with prob `P(G)`. This is the ground-truth outcome the renderer must obey.
- **Update:** only KCs the tutor actually exercised this session get a learning opportunity → apply
  `P(T)` toward mastery. Untaught KCs do not rise. This is what makes "the tutor caused learning" a
  measurable, attributable quantity.

**Per-item memory / forgetting — HLR or FSRS** (RESEARCH-BACKING §2.3). Standard BKT ignores
forgetting; the experiment turns on retention after gaps, so decay every item between sessions:
- **Half-Life Regression (Duolingo, Settles & Meeder 2016):** recall `p = 2^(−Δ/h)`, Δ = days since
  last practiced, `h` = memory half-life; `h = 2^(Θ·x)`, x = features (counts of past correct /
  incorrect / lexeme). Trained on >12M sessions; error ≈ half of Leitner. Start with HLR — it's the
  simplest model that gives a per-item, per-student half-life you can decay in wall-clock between
  sessions.
- **FSRS (open-source DSR: Difficulty/Stability/Retrievability)** is a drop-in richer alternative if
  HLR proves too coarse; retrievability decays on the forgetting curve, review when R hits target
  (~0.9). Adopt wholesale (there's a maintained library) rather than hand-rolling. **Pick HLR for the
  first slice; leave an interface seam so FSRS can swap in.**
- Anchor the decay rate to the Ebbinghaus replication (Murre & Dros 2015: ~50% loss in an hour, ~70%
  in a day absent review) and reward **spacing** (Carpenter 2018: spaced ≈ +20% retention at equal
  time) so a tutor that schedules review well earns a compounding advantage.

### 4.2 Student profile (defensible, per RESEARCH-BACKING §3.1)

Each simulated student is a config object with, at minimum:
1. **CEFR level** (global, A1–C2) + can-do descriptors for the target skill — acts as the **ceiling**
   the renderer may not exceed.
2. **KC mastery vector** over the target inventory, initialized to the level's criterial coverage
   (an A1 student starts with A1 KCs partly mastered, B1+ KCs unknown).
3. **Per-item memory state** (half-life / stability) so retention is trackable.
4. **L1 background** → predicts transfer/interlanguage errors (interlanguage is L1-dependent).
5. **Error repertoire** — attested interlanguage error types for that level+L1 with base rates
   (over-regularization, article omission, gender agreement, false friends). Seed from the lesson
   targets + known L2-error patterns; keep it a small explicit table per (L1, level).
6. **Trait params** — `P(T)`, slip, guess, engagement/consistency, and a fixed **RNG seed**.
7. **Affective-filter modifier** (Krashen proxy) — anxiety/motivation multiplier on effective
   learning rate.

Declare the **Epistemic State Spec at E3/E4** (RESEARCH-BACKING §5.3): the student's knowledge is
explicit, code-controlled, and evolving — not left in LLM context.

### 4.3 Renderer mechanism — the key trick

The validated pattern is **Interpret → Reflect → Respond over external state** (TeachTune), where
**Reflect = the code-side state update, NOT the LLM remembering anything** (RESEARCH-BACKING §2.4):

1. **Sample ground truth first, in code.** For each item the tutor is probing this turn, draw
   correct/incorrect from the current state (§4.1) — including which *type* of error, from the profile's
   error repertoire.
2. **Then instruct the renderer LLM** (local Qwen `:9000`): *"You are an [A2] learner of [Spanish],
   L1=[English]. You DO know KCs {…}; you do NOT know {…}. On this item you [got it right / made a
   past-tense over-regularization error]. Produce ONLY the learner utterance that realizes exactly that
   outcome, at or below A2. Do not explain."* The LLM controls surface form; **the state decides
   substance.**
3. **Re-inject state every turn.** Rebuild the profile from state at the start of each session and
   reset renderer context per session, so persona/distribution drift (>30% by turn 8–12) can't make
   the student's level wander independently of teaching.
4. **Inject level-appropriate errors deliberately** (Wu et al. *Embracing Imperfection*), else the LLM
   reverts to near-expert output and everyone "passes" → ceiling effect kills variant discrimination.

**Manipulation check (mandatory):** the student's *un-tutored* output must classify at the target CEFR
level. Run a CEFR classifier (or a rule/lexical proxy from `lessons.json` criterial features) over a
sample of renderer outputs; if an "A1" student reads as B2, the ceiling/error-injection is broken —
fix before running anything.

---

## 5. Tutor variants (Gemini Flash; fixed model + decoding)

One tutor model, one decoding config, only the **system prompt** differs. Prompts stay short and
declarative (Fable/Gemini both degrade on over-scaffolded prompts). Suggested ladder (from
RESEARCH-BACKING §5.1; extend with ablations as needed):

- **V0 — placebo / negative control.** Content-free or answer-only: no pedagogy, no scaffolding, no
  review scheduling. **Must score ⟨g⟩ ≈ 0.** This is a live falsifier, not a baseline-for-flavor.
- **V1 — comprehensible input (i+1).** Target ≥95% known-token input: operationalize "comprehensible"
  concretely as *fraction of tokens whose KCs the student's state marks as known* (do NOT claim to
  test Krashen per se — i+1 is not cleanly falsifiable; test the concrete lever).
- **V2 — spaced-retrieval scheduler.** Tutor chooses which KCs to review based on the FSRS/HLR memory
  state (surface items whose recall has decayed toward the target). Tests whether scheduling review
  drives retention.
- **V3 — corrective-feedback strategy.** Principled error correction (recast vs explicit correction,
  elicit production rather than supply the answer).
- **V4 — full stack.** V1 + V2 + V3 combined.

Independent variable = variant. Hold tutor model/decoding fixed across all. Add ablations (V1−, V2−…)
only after the slice works.

---

## 6. Session loop (per learner-run)

Simulated time is the spine. One learner-run:

1. **Pre-test boss battle** (held-out, IRT-calibrated) → baseline ability/mastery per KC-set.
2. **N teaching sessions**, spaced on a wall-clock (e.g. session-to-session gaps of 1–3 sim-days,
   configurable):
   - Tutor (variant) selects KCs and teaches → produces input/feedback.
   - Student **responds from state** (§4.3): code samples correctness, LLM renders.
   - **Code updates mastery** — only exercised KCs rise (apply `P(T)`).
   - **Between sessions, advance the clock and decay every item's recall** (HLR/FSRS). This is the
     forgetting that makes "long-run gain" real.
3. **Immediate post-test** after session N.
4. **Delayed post-test** after an un-taught gap (e.g. 7–14 sim-days) during which state decays →
   **retention**.
5. **Far-transfer probe** — novel item formats/contexts the tutor never drilled (see §7.3).
6. Log the full state trajectory + every dialogue turn to disk (JSONL) for audit.

Persona-drift guard: reset renderer context each session; rebuild student from state; never rely on
the LLM's chat memory for knowledge.

---

## 7. Boss battles (assessment)

### 7.1 Held-out, ground-truth, rule-based
The boss battle scores the **external state**, not self-report and not free-chat vibes. Draw items
from the KC inventory; the student's answer is produced by the same **state-sampling** mechanism
(§4.3), so the test reads true mastery through the slip/guess veil — exactly like a real test.
Because the answer is generated from a known state via known items, **correctness is deterministic
given the state** → grading is rule-based, no LLM judgment needed. This sidesteps the judge problem.

### 7.2 IRT-calibrated, pre/immediate/delayed
Put items on a known difficulty scale (IRT / Duolingo-Birdbrain-style logistic ability×difficulty) so
pre/post are on one scale and you measure ability *change*, not raw score. Rotate item forms across
pre/post to block item-level memorization.

### 7.3 Near vs far transfer, production not just recognition
- **Test transfer, not memorized items.** Separate the KCs the tutor is told to teach from the exact
  items tested. Draw boss-battle items from a **held-out pool the tutor never sees**.
- Report **near transfer** (same content/format) AND **far transfer** (novel format/context)
  separately — far-transfer gains are the credible ones.
- Score **productive** skill (generation), not only recognition/MCQ — a language tutor's target is
  production.

### 7.4 (Secondary) tutor process rubrics
Optionally score the tutor's *moves* independently of outcome, using published rubrics (BEA 2025 /
MRBench four tracks: mistake ID, mistake location, guidance, actionability; MathTutorBench's
expertise-vs-pedagogy trade-off, adapted to language). Keeps "good prompt" defined separately from the
gain it's supposed to cause. Nice-to-have, not slice-critical.

---

## 8. Metrics

**Primary — normalized learning gain (Hake 1998):**

```
⟨g⟩ = (post − pre) / (100 − pre)
```

gain as a fraction of headroom, comparable across starting levels. Bands: <0.3 low, 0.3–0.7 medium,
>0.7 high. Report ⟨g⟩ **immediate** and ⟨g⟩ **delayed (retention)** per student per KC-set.

**Also:** per-KC mastery-trajectory slope; **far-transfer** score; retention ratio (delayed/immediate).
The H1 signal is **delayed & far-transfer advantage larger than immediate** — real learning, not
cramming.

**Free-text scoring (only where rule-based can't reach — e.g. open production quality):** use the
**cross-family judge = Gemma-4 on `:8013`** (already running; NOT Gemini, NOT Qwen). Blind + shuffled
presentation (defeat position bias), explicit rubric anchors, and a **human-scored calibration
subset** to report judge–human agreement (κ) as a validity statistic. Keep this path small; prefer
rule-based grading everywhere possible.

**Effect-size anchors (sanity, RESEARCH-BACKING §4.2):** human tutoring d≈0.79, step-based ITS≈0.76,
sub-step≈0.40 (VanLehn 2011); ITS vs teacher g≈0.42, Kulik & Fletcher median 0.66. **If your best
variant beats control by ≫ these, treat it as a suspected simulation artifact and investigate, don't
celebrate.**

---

## 9. Hard rules / validity rig (do not compromise)

These are the difference between an experiment and a demo. Bake them in as asserts/tests.

1. **Paired design — fixed student seeds across variants.** The *same* initialized student state + RNG
   seed runs through *every* tutor variant. Removes between-student variance; enables paired tests.
   Single most powerful control here.
2. **Replicates.** Many seeds per (level × L1 × trait) cell; report distributions + CIs, not point
   wins. Fix and record n before running.
3. **Frozen update rules.** BKT/HLR/FSRS update code is **identical** across variants. Tutor influence
   enters ONLY through which KCs get exercised and whether input was comprehensible — never by editing
   the student's update rule. (Assert the rule module is variant-independent.)
4. **Student blind to condition.** The renderer must never see which tutor variant it's in. No
   "this is the good tutor" leakage.
5. **Placebo must score ⟨g⟩ ≈ 0.** Live falsifier. If V0 shows gain, the pipeline leaks — stop and fix.
6. **Ceiling/floor guards.** Initialize below mastery; cap items so neither control nor treatment
   saturates (counters the near-expert default).
7. **No LLM-vs-LLM circular scoring.** Grade against ground-truth state (rule-based). Never let the
   tutor model or its family grade its own students (self-preference bias is documented). Free-text →
   cross-family judge only, blind, with κ reported.
8. **Grading reproducible from state alone.** Given the logged state + items, a second run must
   reproduce the score deterministically. If it can't, grading is leaking LLM judgment.

Falsification hooks to assert in code: placebo ≈ 0; an "A1" student fails a B2 probe; a deliberately-
good tutor beats placebo; forgetting actually lowers recall across an un-taught gap; the winning
variant's edge survives at **delayed far-transfer**, not just immediate near-transfer.

---

## 10. Constraints & prerequisites

- **RUN PREREQUISITE — local students need Sip Mode OFF.** The Qwen3.6 renderer runs on the local
  llama.cpp lane `:9000`, which is **currently DOWN** (machine in low-power "Sip Mode"; `:9000` and
  `:8003` both refuse connection right now). The harness cannot run students until Sip is off and
  `:9000` is up. Health-check it at startup (`curl :9000/health`) and fail fast with a clear message
  if down. You can *build and unit-test* the state machine, decay, scoring, and validity asserts
  without any LLM; only the renderer + full runs need `:9000`.
- **Cross-family judge is already up:** Gemma-4-E4B on `:8013` (`{"status":"ok"}`). Use it for any
  free-text scoring; no setup needed.
- **Gemini quota — FREE TIER ONLY. No paid Flash.** The tutor runs on free-tier Gemini, and the
  **experiment scale must be designed to fit the free daily budget** — this is a first-class design
  constraint, not a footnote. The whole quota strategy:

  - **Model choice = highest free RPD.** Published figures: `gemini-2.5-flash` free ≈ **250 RPD**;
    **`gemini-3-flash` free ≈ 1,500 RPD** (Google's recommended free model). **Prefer Gemini 3 Flash**
    for the tutor if its free RPD holds on our key — 6× the headroom. Make the tutor model a config
    field so it's one line to switch.
  - **Step 1 of the harness = empirically measure the real per-key daily ceiling.** Published numbers
    conflict with reality: our key (`~/watson-tutor/.gemini-key`) died at **~20 requests/day** on
    2026-06-29 despite the 250/1500 docs (enforced quota can be far below published, by
    region/account-age/model). Build a `measure_quota.py` that fires probe `generateContent` calls
    until 429, reads `error.details[].violations[].quotaId` and the reset behavior, and writes the
    **measured RPD per key** to a budget file. **Everything downstream sizes itself to that measured
    number** — sessions/day, batch size, and how many accounts are needed all derive from it. Never
    plan a batch against the published figure.
  - **(a) Be quota-frugal — minimize Gemini calls per session.** Each tutor turn is one unit of the
    scarce budget, so:
    - Push all token-hungry work onto the **local Qwen students `:9000`** (renderer, any bulk text
      processing) and onto **Gemma `:8013`** (free-text judging) — those are free and unmetered.
    - Keep tutor turns **tight**: short system prompt, bounded `maxOutputTokens`, few turns per
      session. Set `generationConfig.thinkingConfig.thinkingBudget = 0` on JSON/structured calls (else
      ~860 thinking tokens eat `maxOutputTokens` and truncate output).
    - **Cache and batch aggressively.** Cache tutor outputs keyed by (variant, lesson, student-state
      hash) so identical contexts across paired seeds/variants don't re-spend quota. Where the API
      permits, batch multiple probes into one call. Track and log **Gemini-calls-per-learner-run** as a
      budget metric; drive it down.
  - **(b) Checkpoint / resume — treat the daily quota as the throughput unit.** Free quota resets at
    **midnight US-Pacific**, so a large run must **span multiple days**. The harness must checkpoint
    after every session (state trajectory + progress cursor to disk) and **resume exactly where it
    stopped** when it next has budget. On 429 `RESOURCE_EXHAUSTED` for the day, checkpoint and stop
    cleanly (a daily quota does NOT clear in seconds — ignore the `retryDelay` hint). A cron/systemd
    timer or a simple "resume at next PT-midnight" loop turns N days into N× effective volume from a
    single account.
  - **(c) Multi-account rotation — the horizontal scaling mechanism (with a clear risk flag).** To get
    enough tutoring volume on free tier, rotate a small pool of **separate free Google accounts**: N
    accounts ≈ **N× daily quota**. The client wants this as the scaling lever, so build it — but flag
    it plainly in the README and report:
    - **Multiple keys within ONE account/project do NOT add quota** — the metric is
      per-account/per-project, so stacking keys on one account is useless. Only *separate accounts*
      multiply the budget.
    - Using multiple accounts to circumvent free-tier limits **violates Google's ToS** → risk of
      account bans and brittle rotation. This is a Sherloque-gated decision: he provisions/authorizes
      the account pool; the harness just consumes a key list.
    - **Rotation design:** a `KeyPool` that reads `keys.txt` (one API key per line, git-ignored),
      tracks per-key **measured remaining budget** for the PT-day, and hands out the next key with
      budget. On 429 for a key → mark it exhausted-for-today and advance; on per-*minute* rate limits
      (e.g. 10 RPM) → exponential backoff + jitter, not key-switch. When all keys are exhausted for the
      day → checkpoint and sleep until next PT-midnight. Rotation must be deterministic and logged so a
      resumed run is reproducible.
  - **Net:** the experiment is **runnable entirely on free Flash** by being (frugal per call) ×
    (multi-day checkpoint/resume) × (multi-account rotated), all sized to the **measured** ceiling.
    There is no paid path in this design.
- **Orchestrator / budget.** Local Qwen `:9000` does the token-hungry grunt (all renderer calls, any
  bulk text processing); Gemma `:8013` does free-text judging; **Gemini does ONLY the tutor turns and
  is the single scarce, rate-limited resource** — every design choice minimizes Gemini call count.
- **Python env.** Python 3.14.4 is present but **`numpy`/`scipy` are not installed.** Create a venv in
  `experiment/` and pin deps (numpy, scipy, requests/httpx; an FSRS lib if you go that route). Provide
  `requirements.txt` and a one-line setup in the README.

---

## 11. Config schema (single source of run parameters)

One `config.yaml` (or `.json`) drives every run — no hard-coded params. Include at least:

```yaml
languages: [spanish]                 # start with 1; scale to arabic, japanese
cefr_levels: [A1, A2]                # start with 2
tutor_variants: [V0, V1]             # start with placebo vs one real variant
seeds: [ ... ]                       # fixed student seeds; SAME set across all variants (paired)
replicates_per_cell: 5               # seeds × (level × L1 × trait)
sessions_per_run: 6
session_gap_days: [1, 3]             # spacing schedule
delayed_gap_days: 10                 # un-taught retention gap
state_model: {mastery: bkt, forgetting: hlr}   # forgetting swappable: hlr | fsrs
endpoints:
  student_renderer: http://localhost:9000/v1   # Qwen3.6 (must be UP)
  judge: http://localhost:8013/v1               # Gemma-4 cross-family
tutor:
  model: gemini-3-flash        # prefer highest free RPD; fall back to gemini-2.5-flash
  free_tier_only: true         # NO paid Flash — hard constraint
  key_pool_file: keys.txt      # one free-account API key per line (git-ignored); 1+ keys
  measured_rpd_file: budget.json   # written by measure_quota.py; sizes the whole run
  max_output_tokens: 512       # keep tutor turns tight
  thinking_budget: 0           # JSON/structured calls; avoid truncation
  cache_tutor_calls: true      # key by (variant, lesson, student-state hash)
run:
  checkpoint_every_session: true   # resume across PT-day quota resets
  resume: true
  quota_reset: midnight_america_los_angeles
assessment: {pre: true, immediate: true, delayed: true, far_transfer: true, items_held_out: true}
```

---

## 12. Deliverables

Everything under `experiment/`:
- `RESEARCH-BACKING.md` — already present (the lit review; keep, don't edit).
- `README.md` — what it is, setup (venv + deps), how to run the slice, how to read the report.
- `requirements.txt` + venv.
- The harness (Python): state model (BKT + HLR/FSRS), renderer client, tutor-variant prompts, session
  loop, boss-battle engine, metrics/validity layer, cross-family judge client.
- `measure_quota.py` — probes the real per-key daily Gemini ceiling; writes `budget.json`. Run first.
- A `KeyPool` + checkpoint/resume module — free-account key rotation, per-key daily-budget tracking,
  429/RPM backoff, and resume-across-PT-days so a run spans multiple days. `keys.txt` git-ignored.
- `config.yaml` for languages/levels/variants/seeds.
- `runs/` — per-run JSONL logs (full state trajectory + dialogues) for audit.
- **An output report** (Markdown or HTML): learning-gain curves per tutor variant (⟨g⟩ immediate /
  delayed / far-transfer, with CIs), the paired comparison, and the **validity panel** (placebo ⟨g⟩,
  CEFR manipulation-check result, forgetting-decay check, judge–human κ if free-text was scored,
  effect sizes vs ITS anchors). The report must make it obvious whether the harness is trustworthy
  *before* anyone reads the win.
- A unit-test file for the validity asserts (§9), runnable without any LLM.

---

## 13. Build order — SMALL runnable slice first

Prove the pipeline before scaling. **Milestone 1 (slice):** 1 language (Spanish), 2 levels (A1, A2),
V0 (placebo) vs V1 (comprehensible input), a few seeds, 6 sessions + pre/immediate/delayed/transfer.
This must run end-to-end, fit within a single day's *measured* free-tier budget, and pass the validity
checks below. Only then scale to more variants, languages, and replicates (**Milestone 2**), and
finally the **full free-tier batch (Milestone 3)** — sized to the measured RPD, run **frugally +
multi-day (checkpoint/resume across PT-midnight resets) + multi-account-rotated**. Milestone 3 is
Sherloque-gated only on provisioning/authorizing the free-account pool (§10c) — there is no paid path.

Build the LLM-free core first (state machine, decay, sampling, scoring, metrics, validity asserts) and
unit-test it deterministically. Then run `measure_quota.py` to fix the real budget. Wire the renderer
(`:9000`), tutor (Gemini via the `KeyPool`), and judge (`:8013`) after the core is green. This lets
most of the harness be validated with zero quota and while `:9000` is down.

---

## 14. Self-verification (run these before any real batch; report the numbers)

1. **Placebo ≈ 0.** V0 across seeds yields ⟨g⟩ within noise of 0. If not, the pipeline leaks — fix
   before proceeding. (Hard gate.)
2. **A good tutor beats placebo.** A deliberately-strong tutor (or V4) shows ⟨g⟩ clearly > V0. If a
   known-good tutor can't separate from placebo, discrimination is broken (ceiling effect / error
   injection too weak).
3. **Forgetting actually decays.** Recall probability for un-practiced items drops across the un-taught
   gap (assert p_after < p_before by the expected HLR/FSRS amount). If state doesn't decay, "retention"
   is meaningless.
4. **CEFR manipulation check.** Un-tutored student output classifies at its target level (an A1 student
   doesn't read as B2). If it leaks up-level, the renderer ceiling/error-injection is broken.
5. **Grading determinism.** Re-scoring from logged state reproduces the score exactly. If not, LLM
   judgment is leaking into grading.
6. **Paired integrity.** The same seed produced the same initial student state under every variant
   (diff the initial-state dumps across variants; they must be identical).

Report each as pass/fail with the actual figures. A green validity panel is the deliverable that makes
the gain curves worth anything.

---

## 15. Key references (full set + links in `experiment/RESEARCH-BACKING.md`)

Valid student simulation / ESS — arXiv:2601.05473 · sim-student architecture review — arXiv:2511.06078
· low-performer sim ("Embracing Imperfection") — arXiv:2505.19997 · specialised-KT > LLMs —
arXiv:2603.02830 · BKT (Corbett & Anderson 1995) · DKT (Piech 2015) · HLR (Settles & Meeder ACL 2016) +
Duolingo code · DAS3H (Choffin EDM 2019, arXiv:1905.06873) · FSRS (open-spaced-repetition) · Ebbinghaus
replication (Murre & Dros 2015) · CEFR grammar/vocab profiles · normalized gain (Hake 1998) · ITS
meta-analyses (VanLehn 2011; Ma et al. 2014; Kulik & Fletcher 2016) · tutor rubrics (BEA 2025
arXiv:2507.10579; MathTutorBench arXiv:2502.18940) · sycophancy (ELEPHANT arXiv:2505.13995; SycEval
arXiv:2502.08177) · persona drift (arXiv:2511.00222) · LLM-judge self-preference (arXiv:2410.21819).
