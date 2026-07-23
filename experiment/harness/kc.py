"""Knowledge-component inventory parsed from the app's ``lessons.json``.

We do NOT author a new curriculum (brief §2). Every KC, its CEFR level, and the
lesson ordering come straight from the 60 CEFR-tagged lessons the voice app
already ships. Each lesson yields:

  * one GRAMMAR KC  (from ``target_grammar`` — deduped by normalized string)
  * N VOCAB KCs     (one per word in ``target_vocab``)

A KC carries the CEFR level of the *first* lesson that introduces it, which is
what makes the ceiling real: an A1 student starts A1 KCs partly learned and
A2+ KCs unknown (harness §4.2). Lessons keep their order so the session loop can
walk the ladder, and each lesson exposes an ``assessment_targets`` /
``can_do_targets`` payload used by the boss-battle item generator.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

# CEFR ordinal ladder — used to compare a KC's level against a student's level.
CEFR_ORDER = ["A1", "A1+", "A2", "B1", "B1+", "B2", "C1", "C2"]
CEFR_RANK = {lvl: i for i, lvl in enumerate(CEFR_ORDER)}


def cefr_rank(level: str) -> int:
    return CEFR_RANK[level]


@dataclass(frozen=True)
class KC:
    """A single knowledge component (a grammar structure or a vocab item)."""

    kc_id: str
    kind: str  # "grammar" | "vocab"
    label: str  # human-readable surface (the word, or the grammar description)
    level: str  # CEFR level where first introduced
    lesson_id: str  # first lesson that introduces it


@dataclass
class Lesson:
    lesson_id: str
    title: str
    level: str
    unit: int
    topic: str
    grammar_kc: str  # kc_id of this lesson's grammar KC
    vocab_kcs: list[str]  # kc_ids of this lesson's vocab KCs
    assessment_targets: list[str]
    can_do_targets: list[str]
    instructions_for_tutor: str

    @property
    def kc_ids(self) -> list[str]:
        return [self.grammar_kc, *self.vocab_kcs]


@dataclass
class Inventory:
    """The KC graph + ordered lesson plans for one (language, tier)."""

    language: str
    tier: str
    kcs: dict[str, KC] = field(default_factory=dict)
    lessons: list[Lesson] = field(default_factory=list)

    def kcs_at_or_below(self, level: str) -> list[str]:
        r = cefr_rank(level)
        return [k for k, kc in self.kcs.items() if cefr_rank(kc.level) <= r]

    def kcs_above(self, level: str) -> list[str]:
        r = cefr_rank(level)
        return [k for k, kc in self.kcs.items() if cefr_rank(kc.level) > r]

    def kcs_at_level(self, level: str) -> list[str]:
        return [k for k, kc in self.kcs.items() if kc.level == level]

    def lessons_upto(self, level: str) -> list[Lesson]:
        r = cefr_rank(level)
        return [le for le in self.lessons if cefr_rank(le.level) <= r]


def _norm_grammar(s: str) -> str:
    """Normalize a grammar description into a stable KC key fragment."""
    s = s.lower().split("—")[0].split("(")[0].strip()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s[:48] or "grammar"


def load_inventory(lessons_path: str | Path, language: str, tier: str) -> Inventory:
    data = json.loads(Path(lessons_path).read_text(encoding="utf-8"))
    if language not in data:
        raise ValueError(f"language {language!r} not in lessons.json")
    if tier not in data[language]:
        raise ValueError(f"tier {tier!r} not in lessons.json[{language!r}]")

    inv = Inventory(language=language, tier=tier)
    seen_grammar: dict[str, str] = {}  # normalized grammar → kc_id (dedup)

    for raw in data[language][tier]:
        level = raw["level"]
        lid = raw["id"]

        gkey = _norm_grammar(raw["target_grammar"])
        gid = f"g:{language}:{gkey}"
        if gid not in seen_grammar:
            seen_grammar[gid] = gid
            inv.kcs[gid] = KC(
                kc_id=gid,
                kind="grammar",
                label=raw["target_grammar"],
                level=level,
                lesson_id=lid,
            )

        vocab_ids: list[str] = []
        for word in raw["target_vocab"]:
            wkey = re.sub(r"\s+", "_", word.strip().lower())
            vid = f"v:{language}:{wkey}"
            vocab_ids.append(vid)
            if vid not in inv.kcs:  # a word introduced earlier keeps its level
                inv.kcs[vid] = KC(
                    kc_id=vid,
                    kind="vocab",
                    label=word,
                    level=level,
                    lesson_id=lid,
                )

        inv.lessons.append(
            Lesson(
                lesson_id=lid,
                title=raw["title"],
                level=level,
                unit=raw["unit"],
                topic=raw["topic"],
                grammar_kc=gid,
                vocab_kcs=vocab_ids,
                assessment_targets=raw["assessment_targets"],
                can_do_targets=raw["can_do_targets"],
                instructions_for_tutor=raw["instructions_for_tutor"],
            )
        )

    return inv
