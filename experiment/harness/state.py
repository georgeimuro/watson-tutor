"""The simulated student's external knowledge state — the source of truth.

An LLM cannot *be* the learner (brief §1, RESEARCH-BACKING §1.3): prompt-only
students jump novice→expert, can't un-know, default to near-expert, and drift
>30% by turn ~10. So knowledge lives here, in code, and actually updates and
decays. The LLM is only a renderer (see ``renderer.py``) that verbalizes an
outcome this module has already decided.

Two coupled layers per KC:

* **BKT learning** (Corbett & Anderson 1995) — a binary latent ``learned`` bit
  that flips 0→1 on an exercised opportunity with probability P(T), gated by
  how comprehensible the input was and (on error turns) the tutor's feedback.
  Slip P(S) and guess P(G) form the veil the assessment must read through.
* **HLR forgetting** (Settles & Meeder 2016) — a per-KC memory half-life ``h``;
  recall probability ``r = 2^(-Δ/h)`` decays in sim-days since last practice.
  ``h`` grows with successful (ideally spaced) retrievals, so a tutor that
  schedules review well earns a compounding retention advantage.

Generative use (NOT inferential, RESEARCH-BACKING §2.1/§2.4): at query time we
sample the observed outcome from the state — the ground truth the renderer must
obey and the boss battle scores against.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .kc import Inventory, cefr_rank
from .profiles import StudentProfile
from .rng import Streams


@dataclass
class StateParams:
    """Frozen mechanics — identical across all tutor variants (brief §9.3).

    Tutor influence enters ONLY through which KCs get exercised, the
    comprehensibility of input, and feedback — never by editing these rules.
    """

    # BKT
    p_T: float = 0.35  # transition (learn) per comprehensible opportunity
    p_S: float = 0.10  # slip: knows but errs
    p_G: float = 0.20  # guess: doesn't know but correct
    p_L0_known: float = 0.85  # prior-learned for KCs at/below the student level
    p_L0_unknown: float = 0.02  # prior-learned for KCs above the student level

    # HLR half-life (days): h = clamp(h_min + h_base * 2^(θc·nc − θi·ni), min, max)
    h_min: float = 0.5
    h_base: float = 0.5
    theta_c: float = 0.6
    theta_i: float = 0.8
    h_max: float = 120.0

    # comprehensible-input lever (V1): acquisition scales with fraction of known
    # tokens; peaks at the ~95% target (Conti / VanPatten, RESEARCH-BACKING §3.2)
    target_comprehensibility: float = 0.95

    # feedback lever (V3): fraction of P(T) an error turn recovers when the tutor
    # corrects. recast slightly < explicit.
    feedback_gain: dict[str, float] = field(
        default_factory=lambda: {"none": 0.0, "recast": 0.5, "explicit": 0.7}
    )

    # spacing lever (V2): retrieving a faded item (low r) strengthens memory more
    # than massed review (Bjork desirable difficulty; Carpenter 2018).
    spacing_gain: float = 2.0

    # far transfer: only consolidated knowledge (high half-life) transfers to
    # novel formats. transfer_prob ramps 0→1 across [h_tr_min, h_tr_full] days.
    h_transfer_min: float = 2.0
    h_transfer_full: float = 20.0


@dataclass
class KCState:
    learned: bool
    last_seen: float  # sim-time (days) of last practice; -inf if never
    half_life: float
    n_correct: int
    n_incorrect: int
    n_practice: int


@dataclass
class Outcome:
    kc_id: str
    accessible: bool
    correct: bool
    error_type: str | None  # only set on an incorrect production


class Student:
    """A single simulated learner: profile + per-KC state + seeded RNG."""

    def __init__(
        self,
        profile: StudentProfile,
        inventory: Inventory,
        params: StateParams,
    ):
        self.profile = profile
        self.inv = inventory
        self.p = params
        self.streams = Streams(profile.seed)
        self.kcs: dict[str, KCState] = {}
        self._init_state()

    # ---- initialization (deterministic given seed) -----------------------

    def _init_state(self) -> None:
        rng = self.streams.fresh("init")
        srank = cefr_rank(self.profile.level)
        for kc_id, kc in self.inv.kcs.items():
            below = cefr_rank(kc.level) <= srank
            prior = self.p.p_L0_known if below else self.p.p_L0_unknown
            learned = bool(rng.random() < prior)
            if learned:
                # already-known KCs enter with some retrieval history so their
                # half-life isn't brittle at pre-test.
                nc = int(rng.integers(1, 4))
                st = KCState(True, 0.0, self.p.h_min, nc, 0, nc)
                st.half_life = self._half_life(nc, 0)
            else:
                st = KCState(False, float("-inf"), self.p.h_min, 0, 0, 0)
            self.kcs[kc_id] = st

    # ---- memory model ----------------------------------------------------

    def _half_life(self, n_correct: int, n_incorrect: int) -> float:
        exp = self.p.theta_c * n_correct - self.p.theta_i * n_incorrect
        h = self.p.h_min + self.p.h_base * (2.0**exp)
        return float(min(max(h, self.p.h_min), self.p.h_max))

    def recall(self, kc_id: str, now: float) -> float:
        """HLR recall probability r = 2^(-Δ/h) at sim-time ``now`` (days)."""
        st = self.kcs[kc_id]
        if not st.learned or st.last_seen == float("-inf"):
            return 0.0
        delta = max(0.0, now - st.last_seen)
        return float(2.0 ** (-delta / st.half_life))

    def transfer_prob(self, kc_id: str) -> float:
        st = self.kcs[kc_id]
        lo, hi = self.p.h_transfer_min, self.p.h_transfer_full
        return float(min(max((st.half_life - lo) / (hi - lo), 0.0), 1.0))

    # ---- generative response (the ground truth) --------------------------

    def sample_response(
        self,
        kc_id: str,
        now: float,
        rng,
        *,
        far_transfer: bool = False,
        difficulty_penalty: float = 0.0,
        production: bool = True,
    ) -> Outcome:
        """Draw the observed outcome for one item from the current state.

        ``rng`` is supplied by the caller so assessment can use a fresh,
        item-keyed stream (reproducible re-scoring, §14.5)."""
        st = self.kcs[kc_id]
        r = self.recall(kc_id, now)
        accessible = st.learned and (rng.random() < r)
        if accessible and far_transfer:
            accessible = rng.random() < self.transfer_prob(kc_id)

        if accessible:
            correct = rng.random() < (1.0 - self.p.p_S - difficulty_penalty)
        else:
            correct = rng.random() < self.p.p_G

        err = None
        if production and not correct:
            err = self.profile.sample_error(kc_id, self.inv.kcs[kc_id].kind, rng)
        return Outcome(kc_id, accessible, correct, err)

    # ---- learning update (the causal channel) ----------------------------

    def teach(
        self,
        kc_id: str,
        now: float,
        comprehensibility: float,
        feedback: str,
        rng,
    ) -> None:
        """One practice opportunity on ``kc_id``. The ONLY way mastery rises.

        A tutor causes learning solely by (a) choosing to exercise this KC,
        (b) making input comprehensible, and (c) giving feedback on error."""
        st = self.kcs[kc_id]
        affective = self.profile.affective_filter
        comp_factor = min(comprehensibility / self.p.target_comprehensibility, 1.0)

        if not st.learned:
            # acquisition via comprehensible input
            p_learn = self.p.p_T * comp_factor * affective
            if rng.random() < p_learn:
                st.learned = True
                st.n_correct = 1
                st.n_incorrect = 0
                st.n_practice = 1
                st.last_seen = now
                st.half_life = self._half_life(1, 0)
            return

        # retrieval practice on an already-learned KC
        r_before = self.recall(kc_id, now)
        st.n_practice += 1
        got_it = rng.random() < (1.0 - self.p.p_S)
        if got_it:
            # desirable difficulty: a faded retrieval (low r) strengthens more
            strength = 1.0 + self.p.spacing_gain * (1.0 - r_before)
            st.n_correct += int(round(strength))
        else:
            st.n_incorrect += 1
            fb = self.p.feedback_gain.get(feedback, 0.0)
            if rng.random() < self.p.p_T * fb * affective:
                st.n_correct += 1  # feedback recovered the error
        st.half_life = self._half_life(st.n_correct, st.n_incorrect)
        st.last_seen = now

    # ---- introspection (for logging / manipulation checks) ---------------

    def accessible_kcs(self, now: float) -> list[str]:
        """KCs the student can currently produce in expectation (r ≥ 0.5)."""
        return [k for k in self.kcs if self.recall(k, now) >= 0.5]

    def snapshot(self) -> dict:
        return {
            k: {
                "learned": s.learned,
                "last_seen": s.last_seen,
                "half_life": round(s.half_life, 4),
                "nc": s.n_correct,
                "ni": s.n_incorrect,
                "np": s.n_practice,
            }
            for k, s in self.kcs.items()
        }
