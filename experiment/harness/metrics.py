"""Learning-gain metrics and effect-size anchors (brief §8).

Primary outcome is Hake's normalized gain ⟨g⟩ = (post − pre) / (100 − pre):
gain as a fraction of headroom, comparable across starting levels. Bands: <0.3
low, 0.3–0.7 medium, >0.7 high. Reported immediate and delayed (retention), near
and far transfer. The H1 signal is a delayed/far-transfer advantage *larger*
than the immediate one — real learning, not cramming.

Effect sizes are reported against real ITS anchors so an implausibly large win
reads as a suspected simulation artifact, not a triumph (brief §8, §14.2).

numpy only — scipy is not installed on this box and has no py3.14 wheel yet.
"""

from __future__ import annotations

import numpy as np

# Effect-size anchors from the ITS meta-analyses (RESEARCH-BACKING §4.2).
EFFECT_ANCHORS = {
    "human_tutoring_d": 0.79,  # VanLehn 2011
    "step_based_its_d": 0.76,
    "sub_step_its_d": 0.40,
    "its_vs_teacher_g": 0.42,  # Ma et al. 2014
    "kulik_fletcher_median": 0.66,
}


def normalized_gain(pre: float, post: float) -> float:
    """Hake (1998). Guarded against a ceiling pre-score."""
    denom = 100.0 - pre
    if denom <= 1e-9:
        return 0.0
    return (post - pre) / denom


def gain_band(g: float) -> str:
    if g < 0.3:
        return "low"
    if g <= 0.7:
        return "medium"
    return "high"


def bootstrap_ci(
    values, n_boot: int = 4000, alpha: float = 0.05, seed: int = 12345
) -> tuple[float, float, float]:
    """(mean, lo, hi) percentile bootstrap CI. Fixed seed → reproducible."""
    v = np.asarray(values, dtype=float)
    if v.size == 0:
        return (0.0, 0.0, 0.0)
    if v.size == 1:
        return (float(v[0]), float(v[0]), float(v[0]))
    rng = np.random.default_rng(seed)
    means = v[rng.integers(0, v.size, size=(n_boot, v.size))].mean(axis=1)
    lo = float(np.percentile(means, 100 * alpha / 2))
    hi = float(np.percentile(means, 100 * (1 - alpha / 2)))
    return (float(v.mean()), lo, hi)


def paired_cohens_d(diffs) -> float:
    """Cohen's d_z for a paired difference (same seeds across two variants).

    NOTE: in this luck-matched paired sim the diff SD is small by design, so d_z
    runs large and is NOT comparable to the between-subjects ITS anchors — it is
    a *sensitivity* statistic. Use ``cohens_d_independent`` for anchor comparison.
    """
    d = np.asarray(diffs, dtype=float)
    if d.size < 2:
        return 0.0
    sd = d.std(ddof=1)
    if sd <= 1e-9:
        return float("inf") if d.mean() != 0 else 0.0
    return float(d.mean() / sd)


def cohens_d_independent(a, b) -> float:
    """Between-subjects Cohen's d (pooled SD) — comparable to the ITS anchors,
    which are between-groups effect sizes (VanLehn, Ma et al., Kulik-Fletcher)."""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    if a.size < 2 or b.size < 2:
        return 0.0
    na, nb = a.size, b.size
    sp2 = ((na - 1) * a.var(ddof=1) + (nb - 1) * b.var(ddof=1)) / (na + nb - 2)
    sp = sp2**0.5
    if sp <= 1e-9:
        return float("inf") if a.mean() != b.mean() else 0.0
    return float((a.mean() - b.mean()) / sp)


def retention_ratio(g_immediate: float, g_delayed: float) -> float:
    """Delayed / immediate normalized gain. >1 means gain grew at delay."""
    if abs(g_immediate) < 1e-9:
        return 0.0
    return g_delayed / g_immediate


def summarize_gains(pre_post_pairs) -> dict:
    """Given [(pre, post), ...] across seeds → mean ⟨g⟩ + bootstrap CI + band."""
    gains = [normalized_gain(pre, post) for pre, post in pre_post_pairs]
    mean, lo, hi = bootstrap_ci(gains)
    return {
        "mean_g": mean,
        "ci_lo": lo,
        "ci_hi": hi,
        "band": gain_band(mean),
        "n": len(gains),
        "gains": gains,
    }
