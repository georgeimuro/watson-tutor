"""Load and validate ``config.yaml`` into typed objects (brief §11).

No run parameter is hard-coded elsewhere; this is the single source. We validate
only at this boundary (brief §0: validate at system boundaries, not for
impossible internal states)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .kc import CEFR_ORDER
from .state import StateParams


@dataclass
class Cohort:
    content_level: str
    init_level: str


@dataclass
class Config:
    language: str
    tier: str
    lessons_path: str
    cohorts: list[Cohort]
    l1: str
    tutor_variants: list[str]
    seeds: list[int]
    sessions_per_run: int
    session_gap_days: list[float]
    delayed_gap_days: float
    near_per_kc: int
    far_per_kc: int
    state_params: StateParams
    endpoints: dict
    tutor: dict
    run: dict
    config_dir: Path = field(default=Path("."))

    def resolved_lessons_path(self) -> Path:
        p = Path(self.lessons_path)
        return p if p.is_absolute() else (self.config_dir / p).resolve()


def load_config(path: str | Path) -> Config:
    path = Path(path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))

    cohorts = [Cohort(c["content_level"], c["init_level"]) for c in raw["cohorts"]]
    for c in cohorts:
        for lvl in (c.content_level, c.init_level):
            if lvl not in CEFR_ORDER:
                raise ValueError(f"unknown CEFR level {lvl!r} in cohorts")

    sp = StateParams(**raw.get("state_params", {}))
    a = raw.get("assessment", {})

    return Config(
        language=raw["language"],
        tier=raw["tier"],
        lessons_path=raw["lessons_path"],
        cohorts=cohorts,
        l1=raw.get("l1", "english"),
        tutor_variants=raw["tutor_variants"],
        seeds=[int(s) for s in raw["seeds"]],
        sessions_per_run=int(raw["sessions_per_run"]),
        session_gap_days=[float(x) for x in raw["session_gap_days"]],
        delayed_gap_days=float(raw["delayed_gap_days"]),
        near_per_kc=int(a.get("near_per_kc", 2)),
        far_per_kc=int(a.get("far_per_kc", 1)),
        state_params=sp,
        endpoints=raw.get("endpoints", {}),
        tutor=raw.get("tutor", {}),
        run=raw.get("run", {}),
        config_dir=path.parent.resolve(),
    )
