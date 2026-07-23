"""Deterministic, call-order-independent RNG substreams.

The whole validity rig (§9) rests on reproducibility: given a logged state, a
second scoring pass must reproduce the score exactly (§14.5), and the *same*
student seed must produce the *same* initial state under every tutor variant
(§14.6, paired design). We get that by deriving each random draw from a hash of
(base_seed, *labels) rather than from a single global stream whose position
depends on execution order.

Two access patterns:

* ``stream(*labels)``  — a cached, stateful ``Generator`` for an evolving
  process (e.g. the within-session teaching dynamics). Same labels → same
  generator object → continues where it left off.
* ``fresh(*labels)``   — a brand-new ``Generator`` seeded purely from
  (base_seed, labels), created on every call. Used for pointwise, reproducible
  scoring: an assessment item's outcome is a pure function of
  (seed, phase, item_id, kc) and the current state, independent of how much RNG
  the session loop consumed. Re-scoring from a checkpoint reproduces it exactly.

Assessment draws are deliberately keyed WITHOUT the tutor variant, so the
"luck" of a given item is shared across variants and score differences are
driven purely by state differences — a stronger paired comparison.
"""

from __future__ import annotations

import hashlib

import numpy as np


def _seed_from(base_seed: int, labels: tuple) -> int:
    """Map (base_seed, labels) → a 64-bit seed via a stable hash.

    Uses blake2b over a canonical string so the mapping is identical across
    processes and runs (Python's built-in hash() is salted per-process and
    would break determinism / resume)."""
    key = repr((int(base_seed), labels)).encode("utf-8")
    digest = hashlib.blake2b(key, digest_size=8).digest()
    return int.from_bytes(digest, "big")


class Streams:
    """Factory for deterministic RNG substreams rooted at ``base_seed``."""

    def __init__(self, base_seed: int):
        self.base_seed = int(base_seed)
        self._cache: dict[tuple, np.random.Generator] = {}

    def stream(self, *labels) -> np.random.Generator:
        """Cached, stateful generator for an evolving process."""
        if labels not in self._cache:
            self._cache[labels] = np.random.default_rng(
                _seed_from(self.base_seed, labels)
            )
        return self._cache[labels]

    def fresh(self, *labels) -> np.random.Generator:
        """New generator seeded only from (base_seed, labels). Reproducible."""
        return np.random.default_rng(_seed_from(self.base_seed, labels))
