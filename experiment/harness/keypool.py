"""Free-tier Gemini key rotation + per-key daily budget (brief §10).

The tutor is the only metered resource. Free quota is per-account/project and
resets at midnight US-Pacific, so scale comes from three multipliers, all sized
to a *measured* ceiling (never the published figure — our key died at ~20 RPD on
2026-06-29 despite the 250/1500 docs):

  frugal-per-call  ×  multi-day checkpoint/resume  ×  multi-account rotation

Hard facts baked into the rotation and surfaced in the report:
* Multiple keys within ONE account/project do NOT add quota — only *separate
  accounts* multiply it.
* Using multiple accounts to bypass free limits violates Google's ToS — a
  Sherloque-gated decision. This module just consumes a key list he authorizes.

On a per-day 429 (RESOURCE_EXHAUSTED) for a key we mark it exhausted for the PT
day (ignore the retryDelay hint — a daily quota does not clear in seconds) and
advance. When all keys are exhausted, the caller checkpoints and sleeps until the
next PT midnight. Rotation is deterministic and logged so a resumed run
reproduces.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

PT = ZoneInfo("America/Los_Angeles")


def pt_day(now: datetime | None = None) -> str:
    return (now or datetime.now(PT)).astimezone(PT).strftime("%Y-%m-%d")


def _kid(key: str) -> str:
    return hashlib.blake2b(key.encode(), digest_size=6).hexdigest()


class KeyExhausted(RuntimeError):
    """All keys are out of budget for the current PT day."""


class KeyPool:
    def __init__(self, keys_file: str | Path, budget_file: str | Path,
                 default_rpd: int = 250):  # published gemini-2.5-flash free RPD; let the REAL Gemini 429 govern, not a stale guess
        self.keys_file = Path(keys_file)
        self.budget_file = Path(budget_file)
        self.keys = self._load_keys()
        self.default_rpd = default_rpd
        self.state = self._load_budget()

    def _load_keys(self) -> list[str]:
        if not self.keys_file.exists():
            return []
        out = []
        for line in self.keys_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                out.append(line)
        return out

    def _load_budget(self) -> dict:
        if self.budget_file.exists():
            return json.loads(self.budget_file.read_text())
        return {"measured_rpd": None, "per_key": {}}

    def save(self) -> None:
        self.budget_file.write_text(json.dumps(self.state, indent=2))

    def _rpd(self) -> int:
        return int(self.state.get("measured_rpd") or self.default_rpd)

    def _key_rec(self, key: str) -> dict:
        kid = _kid(key)
        rec = self.state["per_key"].get(kid)
        today = pt_day()
        if rec is None or rec.get("day") != today:
            rec = {"day": today, "used": 0}
            self.state["per_key"][kid] = rec
        return rec

    def remaining(self, key: str) -> int:
        return max(0, self._rpd() - self._key_rec(key)["used"])

    def total_remaining_today(self) -> int:
        return sum(self.remaining(k) for k in self.keys)

    def acquire(self) -> str:
        """Return the next key with budget today, else raise KeyExhausted."""
        if not self.keys:
            raise KeyExhausted(
                "no keys in keys.txt — provision free-account keys (Sherloque-gated)"
            )
        for key in self.keys:
            if self.remaining(key) > 0:
                return key
        raise KeyExhausted("all keys exhausted for the PT day; checkpoint and resume")

    def record_success(self, key: str) -> None:
        self._key_rec(key)["used"] += 1
        self.save()

    def mark_exhausted(self, key: str) -> None:
        """Per-day 429 → burn the rest of today's budget for this key."""
        self._key_rec(key)["used"] = self._rpd()
        self.save()

    def set_measured_rpd(self, rpd: int) -> None:
        self.state["measured_rpd"] = int(rpd)
        self.save()
