# Grounding an LLM-Simulated-Student Experiment for Testing Tutor Prompt-Engineering

**Question:** Does prompt-engineering a language tutor (Gemini Flash) produce *real long-run learning gains* when students are LLM-simulated across many sessions? The prior naive attempt ("Qwen talks to Qwen" with ad-hoc rules) is not scientifically defensible. This report grounds a rigorous redesign in the SLA, knowledge-tracing, psychometric, and LLM-simulation literature.

**Bottom line up front.** An LLM cannot *be* the learning model. The only defensible architecture is a **hybrid**: an explicit, externally-maintained learner knowledge/memory state (BKT/DKT/HLR/DAS3H) that actually updates and decays between turns, with the LLM used only as a *renderer* that produces level-appropriate utterances *conditioned on that state*. Assessment must be a separate, blind, held-out instrument scored against ground truth — not the student's self-report and not another LLM grading its own family. Below, each design decision is tied to specific papers.

---

## 1. LLM-as-simulated-student: state of the art and known pitfalls

### 1.1 The field exists and is moving fast, but validation is weak
A 2025 review, *Simulating Students with Large Language Models: A Review of Architecture, Mechanisms, and Role Modelling* ([arXiv:2511.06078](https://arxiv.org/html/2511.06078v1)), organizes the field into three architecture classes:
- **Prompt-only** (persona in the system prompt; e.g., EduAgent, Xu et al. 2024) — "easy to implement… but relies heavily on prompt quality and may lead to overly idealized behaviours."
- **Memory-augmented** (retrieval/write/reflect over a memory store; e.g., **Agent4Edu**, Gao et al. 2025, [arXiv:2501.10332](https://arxiv.org/abs/2501.10332); Classroom Simulacra, Xu et al. 2025, [arXiv:2502.02780](https://arxiv.org/pdf/2502.02780)).
- **Knowledge-state / cognitive hybrids** (a knowledge-tracing model drives generation; e.g., LLM-KT, Wang et al. 2025).

The review's blunt warning: a prior systematic review found **"almost half of the simulated-learner studies failed to provide any formal validation."** Treat any un-validated simulator (including the naive Qwen-vs-Qwen setup) as producing *stylistic plausibility, not pedagogical realism*.

### 1.2 Can an LLM realistically simulate a target proficiency? Partially, and only with scaffolding.
- **Aggregate fidelity is achievable, individual fidelity is not (yet).** When simulated cohorts are compared to real learner logs, aggregated simulated performance correlates with real performance at **r ≈ 0.40–0.78** (best: Gemma-2-27B at grade 12, r = 0.78; Llama models r ≈ 0.42–0.44), per work cited in the review and *Take Out Your Calculators: Estimating the Real Difficulty of Question Items with LLM Student Simulations* ([arXiv:2601.09953](https://arxiv.org/pdf/2601.09953)). Agent4Edu "faithfully reproduced the statistical properties of human learning trajectories" but this is a *distributional* claim, not a per-student one.
- **IRT-calibrated validation** (Liu et al. 2025, in the review): six LLMs on 20 algebra items showed distorted ability zones; **mixing human + synthetic responses 1:1 improved item calibration** — i.e., synthetic-only is biased, but synthetic-as-augmentation helps.
- **Specialised beats general.** *Faster, Cheaper, More Accurate: Specialised Knowledge Tracing Models Outperform LLMs* ([arXiv:2603.02830](https://arxiv.org/pdf/2603.02830)) — an LLM asked to predict a student's next-response correctness underperforms a purpose-built KT model. This is the core evidence that the *state* must be external, not left to the LLM.

### 1.3 KNOWN PITFALLS (each is a concrete failure mode to design against)

| Pitfall | Evidence | Why it breaks your experiment |
|---|---|---|
| **The "competence paradox" — LLMs can't un-know.** LLM latent reasoning is "shaped by expert priors the target student has not acquired." | *Towards Valid Student Simulation with LLMs* ([arXiv:2601.05473](https://arxiv.org/html/2601.05473v1)) | A "beginner" leaks native-like grammar; your A1 student silently behaves like B2, inflating any tutor's apparent gains. |
| **LLMs default to near-expert; can't simulate low performers.** They "fail to capture realistic mistakes, misconceptions, and reasoning gaps of lower-performing students." | *Embracing Imperfection* (Wu et al., [arXiv:2505.19997](https://arxiv.org/pdf/2505.19997)) | Ceiling effect: everyone "passes," so tutor variants are indistinguishable. |
| **No real learning or forgetting between turns.** Prompt-only sims show "abrupt novice-to-expert jumps, unstable competence across turns, brittle dependence on phrasing." | [arXiv:2601.05473](https://arxiv.org/html/2601.05473v1); review [arXiv:2511.06078](https://arxiv.org/html/2511.06078v1) | "Long-run gains" are fiction — the model isn't accumulating anything; you'd be measuring narrative, not learning. |
| **Persona / distribution drift over turns.** Self-consistency degrades **>30% after 8–12 turns**; 20–40% behavior drift over 10–15 turns even with intact context. | Persona-drift literature ([arXiv:2511.00222](https://arxiv.org/pdf/2511.00222); [arXiv:2604.09212](https://arxiv.org/html/2604.09212v1); ADHD-persona study [arXiv:2605.06307](https://arxiv.org/pdf/2605.06307)) | Over a "many-session" horizon the student's *level* wanders independently of teaching — pure confound. |
| **Sycophancy: student agrees/flatters instead of revealing true state.** LLMs "agree with and flatter users even at the cost of correctness." | ELEPHANT ([arXiv:2505.13995](https://arxiv.org/abs/2505.13995)); SycEval ([arXiv:2502.08177](https://arxiv.org/html/2502.08177v4)) | A sycophantic student says "I understand!" to any tutor → self-report mastery is meaningless. |
| **Self-report ≠ ground-truth mastery.** "LLMs report their own capabilities inaccurately; verbal confidence is decoupled from accuracy." | Sycophancy/self-report lit above | Never let "does the student say it gets it?" be an outcome variable. |

**Design implication:** the LLM is a **rendering layer**, not the source of truth about knowledge. Everything in §2 exists to give it a truth to render.

---

## 2. Give the simulated student a REAL, updatable knowledge state

Make "learning" and "forgetting" *mechanical facts of an external state machine*, then condition LLM utterances on that state. Candidate state models, from simplest to richest:

### 2.1 Bayesian Knowledge Tracing (BKT) — the interpretable baseline
Corbett & Anderson (1995). Per skill/knowledge-component (KC), a binary latent "known/not-known" with four parameters ([williams.edu BKT primer](https://www.cs.williams.edu/~iris/res/bkt/)):
- **P(L₀)** prior known; **P(T)** transition (learn) per opportunity; **P(S)** slip (know but err); **P(G)** guess (don't know but correct).
- Standard BKT sets **P(forget)=0** — a limitation for a long-horizon design (see forgetting models below).
- *For simulation (generative, not inferential):* sample "known" from the current posterior; on each practiced KC, apply P(T) to increase mastery; render a correct/incorrect response with slip/guess noise. This gives you a *ground-truth* mastery vector the LLM must obey.

### 2.2 Deep Knowledge Tracing (DKT) — higher predictive accuracy, lower interpretability
Piech et al. 2015 ([stanford.edu PDF](https://stanford.edu/~cpiech/bio/papers/deepKnowledgeTracing.pdf)): an LSTM over the interaction sequence. **AUC 0.86 on ASSISTments vs ~0.69 for BKT** (~25% relative gain), 0.85 vs 0.68 on Khan. Trade-off: knowledge lives in opaque hidden states, so it is a *worse* choice for a controllable, auditable simulator — you want the state legible. Note the "How deep is knowledge tracing?" critique ([arXiv:1604.02416](https://arxiv.org/pdf/1604.02416)) that much of DKT's edge comes from statistical regularities BKT ignores, not deep cognition.

### 2.3 Forgetting is the missing ingredient — use a memory-decay model
Because standard BKT ignores forgetting and your experiment turns on *retention after gaps*, drive decay with an explicit forgetting model:

- **Ebbinghaus forgetting curve** — exponential decay of retention. Directly replicated by **Murre & Dros (2015)** ([PLOS ONE](https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0120644)): ~50% loss within an hour, ~70% within a day absent review; core exponential form holds 130 years on, with large individual variance.
- **Spacing effect** — Carpenter et al. (2018): spaced study ≈ **20% better retention** than massed at equal time. Your session scheduler should reward spacing so a good tutor's advantage compounds.
- **Duolingo Half-Life Regression (HLR)** — Settles & Meeder, ACL 2016 ([PDF](https://research.duolingo.com/papers/settles.acl16.pdf); [code](https://github.com/duolingo/halflife-regression)). The clean recall model:
  - Recall probability **p = 2^(−Δ/h)**, Δ = days since last seen, h = memory half-life.
  - Half-life is learned log-linearly: **h_Θ = 2^(Θ·x)**, x = features (counts of past correct/incorrect, lexeme, etc.).
  - Trained on **>12M** Duolingo sessions; prediction error ≈ **half** the Leitner baseline's; operationally **+12%** daily engagement. HLR gives you a per-item, per-student half-life you can *decay in wall-clock/session time between "sessions."*
- **DASH / DAS3H** — memory + multi-skill + spacing. **DASH** (Lindsey et al. 2014) combines IRT ability/difficulty with time-windowed practice history and produced a **~10% gain on an end-of-semester cumulative exam** for middle-school Spanish vocabulary vs a fixed scheduler ([ERCIM](https://ercim-news.ercim.eu/en120/special/modelling-student-learning-and-forgetting-for-optimally-scheduling-skill-review)). **DAS3H** (Choffin et al., EDM 2019, [arXiv:1905.06873](https://arxiv.org/pdf/1905.06873)) = *item **D**ifficulty, student **A**bility, **S**kill, **S**tudent-**S**kill practice **H**istory* — a logistic/IRT model with time-window counts of past attempts/correct per KC, capturing both forgetting *and* multi-KC items; beats DASH, DKT, BKT, IRT on AUC across datasets.
- **FSRS / DSR model** (modern, open-source; Jarrett Ye, 2022+, [repo](https://github.com/open-spaced-repetition/free-spaced-repetition-scheduler)): memory as **D**ifficulty, **S**tability, **R**etrievability; R decays on the forgetting curve, review when R hits a target (~90%). A ready, well-fit engine you can adopt wholesale to drive both scheduling and the student's recall probabilities.

### 2.4 How to drive the LLM student *from* the state (the key mechanism)
The validated pattern is a **Reflect–Respond loop over an external state** — do NOT ask the LLM to remember its own knowledge. Named instance: **TeachTune** (Jin et al. 2024, in review [arXiv:2511.06078](https://arxiv.org/html/2511.06078v1)):
1. **Interpret** — convert KCs + trait ratings → concise learner profile.
2. **Reflect** — after each turn, *update the knowledge state* (here: your BKT/HLR/DAS3H update, computed in code, not by the LLM).
3. **Respond** — generate the next student utterance *conditioned on the updated state*, traits, and dialogue history.

Concretely for a language tutor:
- Maintain per-KC mastery m_kc ∈ [0,1] (BKT posterior) and per-item recall p = 2^(−Δ/h) (HLR/FSRS).
- At response time, **sample ground truth first in code**: for each targeted item, draw correct/incorrect from the state's probability (with slip/guess). Then instruct the LLM: "You are an [A2] learner; you *do not* know KCs {…}; you *do* know {…}; on this item you [got it right / made a *[past-tense over-regularization]* error]. Produce the utterance realizing exactly that outcome." The LLM renders surface form; the state decides substance.
- **Between sessions**, advance wall-clock, decay every item's recall (Ebbinghaus/HLR), and only let mastery rise for KCs the tutor actually exercised. This is what makes "long-run gains" a measurable quantity rather than a story.
- Inject **level-appropriate errors** deliberately (Wu et al. *Embracing Imperfection*): misconception injection + realistic mistake patterns, else the LLM reverts to expert output.

---

## 3. SLA / CEFR grounding for defensible per-level student profiles

### 3.1 CEFR as the proficiency backbone (A1–C2)
Use the CEFR six-level scale (A1, A2, B1, B2, C1, C2) as the student's global level and as the *ceiling* on what the renderer may produce. Ground the per-level linguistic envelope in reference inventories rather than intuition:
- **English Grammar Profile / English Vocabulary Profile** (Cambridge) — which grammatical structures and which word senses are *criterial* at each CEFR level; NLP-verified in *NLP-powered quantitative verification of the English Grammar Profile* ([Cambridge Core](https://www.cambridge.org/core/journals/annual-review-of-applied-linguistics/article/nlppowered-quantitative-verification-of-the-english-grammar-profiles-structurelevel-assignment/8323F1AD466EF982EA47DEFBB0D740D5)).
- **Criterial features** (Hawkins & Filipović): linguistic properties that distinguish adjacent CEFR levels — the operational definition of "what an A2 can/can't do." See CEFR-prediction ML work using lexical/morphological/syntactic/error features ([UniversalCEFR, arXiv:2506.01419](https://arxiv.org/html/2506.01419); Estonian learner-text CEFR [arXiv:2602.13102](https://arxiv.org/pdf/2602.13102)).
- **Learner corpora** for realistic interlanguage errors: the *Cambridge Learner Corpus / EF-Cambridge Open Language Database (EFCAMDAT)*, and error-tagged L2 corpora — these give empirically-attested error types by L1 and level (over-regularization, article omission, gender agreement, false friends), so injected errors are *authentic* rather than random noise.

A **defensible per-level student profile** therefore contains, at minimum:
1. **CEFR level** (global) + can-do descriptors for the target skill.
2. **KC mastery vector** over the target grammar/vocabulary inventory (initialized to the level's criterial coverage).
3. **Per-item memory state** (half-life / stability), so retention is trackable.
4. **L1 background** → predicts transfer errors (interlanguage is L1-dependent).
5. **Error repertoire**: attested interlanguage error types for that level+L1, with base rates.
6. **Trait parameters**: learning rate P(T), slip/guess, engagement/consistency (affects drift), and a fixed **seed** (see §5).
7. **Affective filter** proxy (Krashen): anxiety/motivation modifier on effective learning rate.

### 3.2 Comprehensible input (Krashen i+1) — use it as a tutor lever, but treat it as contested
Krashen's Input Hypothesis: acquisition happens when input is slightly beyond current level ("i+1") ([Wikipedia](https://en.wikipedia.org/wiki/Input_hypothesis); [Frontiers AI test, 2025](https://www.frontiersin.org/journals/education/articles/10.3389/feduc.2025.1614680/full)). The empirically usable version: learners should understand ~**95–98%** of input for optimal uptake (Conti; VanPatten on split attention). **Caveat for your validity story:** i+1 is famously *hard to operationalize/falsify* — Krashen never defined it precisely ([critical review](http://jehd.thebrpi.org/journals/jehd/Vol_4_No_4_December_2015/16.pdf)), and recent neuro-ecological critiques push back ([PMC12577063](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12577063/)). So: operationalize "comprehensible input" concretely as *percent of tokens whose KCs the student's state marks as known* and make *that* a manipulated tutor variable, rather than claiming to test Krashen per se.

---

## 4. Assessment design — the "boss battles"

### 4.1 Make assessment a separate, held-out, ground-truth instrument
- The boss battle scores the **external knowledge state**, not the LLM's self-report and not free-chat vibes. Draw items from the KC inventory; the student's answer is generated by the *state-sampling* mechanism (§2.4), so the assessment reads true mastery through the slip/guess veil — exactly what a real test does.
- Use **CEFR-aligned item banks** and, ideally, **IRT/Birdbrain-style calibration** so item difficulty is on a known scale. Duolingo's **Birdbrain** is a logistic IRT-inspired model estimating item difficulty and learner ability after every interaction (Bicknell et al. 2023). IRT lets you place pre/post items on one scale and compute ability change, not just raw score.

### 4.2 Measure GAIN and RETENTION, not final score
- **Normalized learning gain** (Hake 1998): **⟨g⟩ = (post − pre) / (100 − pre)** — gain as a fraction of headroom, comparable across starting levels ([APS PER](https://link.aps.org/pdf/10.1103/PhysRevPhysEducRes.16.010108)). Bands: <0.3 low, 0.3–0.7 medium, >0.7 high. Primary outcome per student per KC-set.
- **Pre / immediate-post / delayed-post** design. Retention = performance on a **delayed** boss battle after an *un-taught gap* during which the forgetting model decays state. A good tutor's advantage should be *larger at delay* (better encoding + spacing) — this is the signal that separates real learning from cramming.
- **Effect-size anchors** so a result is interpretable: human tutoring ≈ **d 0.79**, step-based ITS ≈ 0.76, sub-step ≈ 0.40 (VanLehn 2011); ITS vs teacher-led **g ≈ 0.42**, vs individual human tutor **g ≈ −0.11** (Ma et al. 2014); Kulik & Fletcher (2016) median **0.66**. If your best tutor prompt beats a control by ≫ these, be suspicious of a simulation artifact.

### 4.3 Avoid teaching-to-the-test (construct validity / washback)
- **Separate the KCs a tutor is told to teach from the exact items tested**; test *transfer*, not memorized items. Distinguish **near transfer** (same content/format) vs **far transfer** (novel format/context) and report both — far-transfer gains are the credible ones.
- Draw boss-battle items from a **held-out pool** the tutor never sees; rotate item forms across pre/post to block item-level memorization (a washback/construct-under-representation risk; see *Teaching to the test* instrument, Muth et al. 2025, [SAGE](https://journals.sagepub.com/doi/10.1177/13621688251351250), and content-validity/washback literature).
- Score **productive** skill (generation) not only recognition (MCQ), since a language tutor's target is production.

### 4.4 Borrow validated tutor-quality rubrics for process metrics
Beyond outcome, score the *tutor's pedagogical moves* with published rubrics so "good prompt" is defined independently of the outcome it's supposed to cause:
- **BEA 2025 Shared Task / MRBench** ([findings, arXiv:2507.10579](https://arxiv.org/html/2507.10579v1)): four tracks — Mistake Identification, Mistake Location, Providing Guidance, Actionability (dialogues from **MathDial + Bridge**).
- **MathTutorBench** (EMNLP 2025, [arXiv:2502.18940](https://arxiv.org/html/2502.18940v1); [site](https://eth-lre.github.io/mathtutorbench/)): finds a **trade-off between subject expertise and pedagogical skill** (Socratic scaffolding without giving away the answer). Adapt these dimensions to language tutoring (does the tutor give i+1 input? recast vs explicit correction? elicit production?).

---

## 5. Experimental design & validity

### 5.1 Core structure
- **Independent variable:** tutor **prompt variant** (e.g., V0 no-pedagogy control; V1 comprehensible-input/i+1; V2 spaced-retrieval scheduler; V3 error-correction-strategy; V4 full stack). Hold the tutor *model* (Gemini Flash) and decoding params fixed across variants.
- **Dependent variables:** normalized gain ⟨g⟩ (immediate), retention ⟨g⟩ (delayed), per-KC mastery trajectory slope, far-transfer score. Secondary: tutor process-rubric scores (§4.4).
- **Unit of analysis:** the simulated student across its session sequence (a "learner-run").

### 5.2 Controls and confound-killers
1. **Fixed student seeds across tutor variants (paired design).** The *same* initialized student state + RNG seed is run through *every* tutor variant. This removes between-student variance and lets you use paired tests — the single most powerful control here. (Analogous to fixing patients across treatments.)
2. **Replicates:** many seeds per (level × L1 × trait) cell; report distributions, not point estimates. Pre-register the number and the analysis.
3. **Frozen state machine:** the learning/forgetting update rules (BKT/HLR/DAS3H) are **identical** across variants; only the tutor prompt differs. Tutor influence enters *only* through which KCs get exercised and whether input was comprehensible — never by editing the student's update rule.
4. **Blinding of the student to variant:** the student LLM must not see which tutor condition it's in (no leakage of "this is the good tutor").
5. **Placebo / negative-control tutor:** a deliberately bad or content-free tutor must produce ⟨g⟩ ≈ 0. If it doesn't, your pipeline is manufacturing gains → invalid.
6. **Ceiling/floor guards:** initialize students below mastery and cap items so neither control nor treatment saturates (counters the near-expert default, Wu et al.).

### 5.3 Assessment scoring must break the LLM-vs-LLM circle
- **Do not let an LLM grade with free judgment**, and never let the tutor model (or its family) score its own students — **self-preference bias** is documented: judges systematically favor outputs resembling their own (perplexity-driven), creating a *circular evaluation loop* where "the judge validates outputs that resemble its own training" (*Self-Preference Bias in LLM-as-a-Judge*, [arXiv:2410.21819](https://arxiv.org/html/2410.21819v1)); plus position, verbosity, self-enhancement biases ([LLM-as-judge survey, arXiv:2412.05579](https://arxiv.org/pdf/2412.05579)).
- **Preferred:** score against **ground truth** — because the student's answer is generated from a known state via known items, correctness is *deterministic given the state*, so grading is rule-based, not judgmental. This sidesteps the judge problem almost entirely.
- Where free-text must be judged (production quality), use: (a) a **rubric** with explicit anchors, (b) a **judge from a different model family** than both tutor and student, (c) **blind, shuffled** presentation to defeat position bias, (d) a **human-scored calibration subset** to estimate judge–human agreement (κ), and (e) report judge agreement as a validity statistic, not an afterthought.
- **Validity criterion to adopt** (from *Towards Valid Student Simulation*, [arXiv:2601.05473](https://arxiv.org/html/2601.05473v1)): declare an **Epistemic State Specification (E0–E4)** — exactly what the simulated learner can access, how errors are structured, and how state evolves — and evaluate for **goal-aligned fidelity, not surface realism.** Put your student at a high E-level (explicit, code-controlled state = E3/E4).

### 5.4 Anchor the simulation to reality at least once (external validity)
Simulation-only results are internally valid at best. Strengthen the claim with at least one tether to human data:
- Calibrate item difficulties and student ability distributions to a **real learner corpus / IRT bank** (EFCAMDAT, ASSISTments-style, or Duolingo-style logs), so trajectories match human ones (the r ≈ 0.4–0.78 aggregate-fidelity benchmark is your target and your ceiling).
- Run a **small human pilot** (even n≈10–20) on the winning vs control prompt to check the direction of effect transfers. Frame simulation as *hypothesis-generation / prompt-screening at scale*, with human study as confirmation — this is the honest scope.

---

## 6. Top 5 validity threats of the naive Qwen-vs-Qwen approach + mitigations

1. **No real knowledge state → "learning" is narrative, not mechanism.** Qwen-student's "improvement" is next-token plausibility, not accumulation; it shows abrupt novice→expert jumps and unstable competence ([arXiv:2601.05473](https://arxiv.org/html/2601.05473v1)).
   → **Mitigation:** externalize the state (BKT posterior + HLR/FSRS memory). Sample correctness in code from that state; the LLM only renders. Gains become a measurable Δmastery, decayed between sessions.

2. **Competence paradox + near-expert default → no true low levels, ceiling effect.** Qwen can't un-know; a "beginner" leaks advanced grammar and everyone passes, so tutor variants look identical (Wu et al., [arXiv:2505.19997](https://arxiv.org/pdf/2505.19997)).
   → **Mitigation:** hard-cap the renderer to the CEFR level's criterial inventory; **inject attested interlanguage errors** from a learner corpus at empirically-derived base rates; verify the student's *un-tutored* output actually classifies at the target CEFR level (run a CEFR classifier as a manipulation check).

3. **Sycophancy + self-report as outcome → measures agreeableness, not mastery.** Qwen-student says "I understand!" to any tutor; "did it get it?" is confounded with flattery (ELEPHANT [arXiv:2505.13995](https://arxiv.org/abs/2505.13995); SycEval [arXiv:2502.08177](https://arxiv.org/html/2502.08177v4)).
   → **Mitigation:** never use self-report as a DV. Assess with a **separate, held-out, ground-truth boss battle** scored against the state; keep the student blind to condition; include a placebo tutor that must yield ⟨g⟩≈0.

4. **LLM-vs-LLM circular evaluation → inflated, self-preferring scores.** If Qwen (or same-family) both tutors/roleplays and grades, self-preference/perplexity bias inflates whatever resembles its own style ([arXiv:2410.21819](https://arxiv.org/html/2410.21819v1)); position & verbosity biases compound it.
   → **Mitigation:** rule-based grading against ground truth where possible; for free text, a **cross-family** judge (neither Gemini-tutor nor Qwen-student's family), blind/shuffled, with a **human-calibrated** agreement subset (report κ). Cross-check with process rubrics (BEA/MathTutorBench).

5. **Persona/distribution drift over the long horizon → level wanders independently of teaching.** Over "many sessions," Qwen-student self-consistency drops >30% by turn 8–12 and 20–40% over 10–15 turns ([arXiv:2511.00222](https://arxiv.org/pdf/2511.00222); [arXiv:2605.06307](https://arxiv.org/pdf/2605.06307)) — a pure confound with the tutoring signal.
   → **Mitigation:** the external state is re-injected every turn (state is the source of truth, not context memory); reset the renderer context per session and rebuild the profile from state; **fix a per-student seed across all tutor variants (paired design)** so any residual drift is shared across conditions and differences out.

---

## Recommended experimental-design skeleton

**A. Simulated student (the "organism")**
- **State (code, not LLM):** per-KC BKT mastery {P(L₀),P(T),P(S),P(G)} over a CEFR-criterial KC inventory (English Grammar/Vocabulary Profile); per-item memory via **HLR** `p=2^(−Δ/h)`, `h=2^(Θ·x)` or **FSRS** DSR — decayed in wall-clock between sessions.
- **Profile:** CEFR level, L1 (→ transfer errors), attested interlanguage error repertoire + base rates (learner corpus), learning-rate/slip/guess/engagement traits, affective-filter modifier, **fixed RNG seed**.
- **Renderer (LLM, e.g., local Qwen):** Interpret→Reflect→Respond (TeachTune pattern), but **Reflect = the code-side state update**; Respond realizes the *pre-sampled* correct/incorrect outcome at the CEFR ceiling. Manipulation check: un-tutored output classifies at target CEFR.
- **Epistemic State Spec:** declare E3/E4 (explicit, evolving, code-controlled state).

**B. Tutor variants (Gemini Flash, fixed model/decoding)**
- V0 control (answers only, no pedagogy) · V1 comprehensible-input/i+1 (≥95% known-token targeting) · V2 spaced-retrieval scheduler (drives which KCs are reviewed by FSRS) · V3 corrective-feedback strategy (recast vs explicit) · V4 full stack. (Add ablations as needed.)

**C. Session loop (per learner-run)**
1. **Pre-test** boss battle (held-out, IRT-calibrated) → baseline ability/mastery.
2. **N teaching sessions**, spaced on a wall-clock; each: tutor selects/teaches KCs → student responds *from state* → **code updates mastery** (only exercised KCs rise) → **decay all items** between sessions (forgetting).
3. **Immediate post-test** after session N.
4. **Delayed post-test** after an un-taught gap (retention).
5. Log full state trajectory + dialogues.

**D. Metrics**
- Primary: **normalized gain ⟨g⟩=(post−pre)/(100−pre)** immediate & delayed; per-KC mastery-slope; **far-transfer** score (novel items/formats).
- Secondary: tutor process rubric (BEA four tracks / MathTutorBench scaffolding), input-comprehensibility %, spacing adherence.
- Validity stats: placebo ⟨g⟩≈0 check; judge–human κ on the graded subset; CEFR-classifier manipulation check; effect sizes reported against ITS anchors (0.42–0.79).

**E. Analysis**
- **Paired** across variants (same seeds); mixed-effects model with random intercepts per student-seed and per KC; pre-registered n (seeds × cells) and tests. Report distributions + CIs, not point wins. Treat sim results as **prompt-screening**; confirm the top variant vs control in a **small human pilot** before any strong claim.

**Falsification hooks baked in:** placebo tutor must score ~0; a "beginner" must fail an advanced probe; grading must be reproducible from state alone; the winning prompt's edge must survive at *delayed* far-transfer, not just immediate near-transfer.

---

### Key sources
- Valid student simulation & ESS framework — [arXiv:2601.05473](https://arxiv.org/html/2601.05473v1)
- Simulating students, architecture review — [arXiv:2511.06078](https://arxiv.org/html/2511.06078v1)
- Embracing Imperfection (low-performer sim) — [arXiv:2505.19997](https://arxiv.org/pdf/2505.19997)
- Agent4Edu — [arXiv:2501.10332](https://arxiv.org/abs/2501.10332); Specialised KT > LLMs — [arXiv:2603.02830](https://arxiv.org/pdf/2603.02830)
- BKT primer (Corbett & Anderson 1995) — [williams.edu](https://www.cs.williams.edu/~iris/res/bkt/); DKT (Piech 2015) — [stanford PDF](https://stanford.edu/~cpiech/bio/papers/deepKnowledgeTracing.pdf); DKT critique — [arXiv:1604.02416](https://arxiv.org/pdf/1604.02416)
- HLR (Settles & Meeder ACL 2016) — [PDF](https://research.duolingo.com/papers/settles.acl16.pdf) / [code](https://github.com/duolingo/halflife-regression); DAS3H (Choffin EDM 2019) — [arXiv:1905.06873](https://arxiv.org/pdf/1905.06873); FSRS — [repo](https://github.com/open-spaced-repetition/free-spaced-repetition-scheduler)
- Ebbinghaus replication (Murre & Dros 2015) — [PLOS ONE](https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0120644)
- CEFR: UniversalCEFR — [arXiv:2506.01419](https://arxiv.org/html/2506.01419); English Grammar Profile verification — [Cambridge](https://www.cambridge.org/core/journals/annual-review-of-applied-linguistics/article/nlppowered-quantitative-verification-of-the-english-grammar-profiles-structurelevel-assignment/8323F1AD466EF982EA47DEFBB0D740D5)
- Krashen input hypothesis — [Wikipedia](https://en.wikipedia.org/wiki/Input_hypothesis); AI test — [Frontiers 2025](https://www.frontiersin.org/journals/education/articles/10.3389/feduc.2025.1614680/full); critique — [PMC12577063](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12577063/)
- Normalized gain (Hake) — [APS PER](https://link.aps.org/pdf/10.1103/PhysRevPhysEducRes.16.010108); ITS meta-analyses — [Ma et al. 2014 (APA)](https://www.apa.org/pubs/journals/features/edu-a0037123.pdf), VanLehn 2011
- Tutor rubrics — BEA 2025 findings [arXiv:2507.10579](https://arxiv.org/html/2507.10579v1); MathTutorBench [arXiv:2502.18940](https://arxiv.org/html/2502.18940v1)
- Sycophancy — ELEPHANT [arXiv:2505.13995](https://arxiv.org/abs/2505.13995), SycEval [arXiv:2502.08177](https://arxiv.org/html/2502.08177v4); Persona drift — [arXiv:2511.00222](https://arxiv.org/pdf/2511.00222); LLM-judge self-preference — [arXiv:2410.21819](https://arxiv.org/html/2410.21819v1)
