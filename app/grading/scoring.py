"""Configurable, transparent scoring computed only from executed tests and checks.

Rules:
- Each category has a fixed number of points; the maximum total is ``max_score`` (100).
- A category's points are split evenly across its tests (or integrity checks).
- Only a test whose outcome is ``passed`` earns points. Failed, errored, skipped
  and *not executed* tests earn nothing.
- If any expected test or check was not executed, the score is flagged incomplete.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.core.exceptions import TaskConfigError

OUTCOMES = ("passed", "failed", "error", "skipped", "not_executed")
SOURCES = ("tests", "integrity")


@dataclass(frozen=True)
class CategoryConfig:
    id: str
    label: str
    points: float
    source: str
    items: tuple[str, ...]


@dataclass(frozen=True)
class GradingConfig:
    max_score: float
    categories: tuple[CategoryConfig, ...]

    def test_ids(self) -> list[str]:
        return [t for c in self.categories if c.source == "tests" for t in c.items]

    def category_of(self, test_id: str) -> str | None:
        for category in self.categories:
            if category.source == "tests" and test_id in category.items:
                return category.id
        return None


@dataclass
class Outcome:
    id: str
    outcome: str
    duration: float | None = None
    message: str | None = None


@dataclass
class CategoryScore:
    id: str
    label: str
    source: str
    points_possible: float
    points_earned: float
    total: int
    passed: int
    executed: int
    complete: bool
    failed_items: list[str] = field(default_factory=list)
    not_executed_items: list[str] = field(default_factory=list)
    explanation: str = ""


@dataclass
class ScoreResult:
    total: float
    max_score: float
    complete: bool
    categories: list[CategoryScore]
    unexpected_tests: list[str]

    @property
    def resolved(self) -> bool:
        return self.complete and self.total >= self.max_score

    def to_dict(self) -> dict:
        data = asdict(self)
        data["resolved"] = self.resolved
        return data


def parse_grading_config(raw: dict) -> GradingConfig:
    try:
        max_score = float(raw["max_score"])
        categories_raw = raw["categories"]
    except (KeyError, TypeError, ValueError) as exc:
        raise TaskConfigError(f"grading config is malformed: {exc}") from exc
    if not isinstance(categories_raw, list) or not categories_raw:
        raise TaskConfigError("grading config must define at least one category")

    categories: list[CategoryConfig] = []
    seen_ids: set[str] = set()
    seen_items: set[str] = set()
    for entry in categories_raw:
        try:
            cid, label, points, source = entry["id"], entry["label"], float(entry["points"]), entry["source"]
        except (KeyError, TypeError, ValueError) as exc:
            raise TaskConfigError(f"grading category is malformed: {entry!r}") from exc
        if source not in SOURCES:
            raise TaskConfigError(f"category {cid!r}: unknown source {source!r}")
        if cid in seen_ids:
            raise TaskConfigError(f"duplicate category id {cid!r}")
        if points <= 0:
            raise TaskConfigError(f"category {cid!r}: points must be positive")
        items = tuple(entry.get("tests" if source == "tests" else "checks", []))
        if not items:
            raise TaskConfigError(f"category {cid!r} has no {'tests' if source == 'tests' else 'checks'}")
        duplicates = seen_items.intersection(items) | {i for i in items if items.count(i) > 1}
        if duplicates:
            raise TaskConfigError(f"items assigned more than once: {sorted(duplicates)}")
        seen_ids.add(cid)
        seen_items.update(items)
        categories.append(CategoryConfig(cid, label, points, source, items))

    total_points = round(sum(c.points for c in categories), 6)
    if total_points != round(max_score, 6):
        raise TaskConfigError(f"category points sum to {total_points}, expected max_score {max_score}")
    return GradingConfig(max_score=max_score, categories=tuple(categories))


def load_grading_config(path: Path) -> GradingConfig:
    if not path.is_file():
        raise TaskConfigError(f"grading config not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise TaskConfigError(f"grading config is not valid JSON: {exc}") from exc
    return parse_grading_config(raw)


def _score_category(category: CategoryConfig, outcomes: dict[str, Outcome] | None) -> CategoryScore:
    total = len(category.items)
    per_item = category.points / total
    passed = 0
    failed: list[str] = []
    missing: list[str] = []
    for item in category.items:
        result = None if outcomes is None else outcomes.get(item)
        if result is None or result.outcome == "not_executed":
            missing.append(item)
        elif result.outcome == "passed":
            passed += 1
        else:
            failed.append(item)
    executed = total - len(missing)
    earned = round(per_item * passed, 2)
    complete = not missing
    noun = "tests" if category.source == "tests" else "integrity checks"
    explanation = f"{passed}/{total} {noun} passed ({earned:g}/{category.points:g} pts)."
    if failed:
        explanation += f" {len(failed)} failed."
    if missing:
        explanation += f" {len(missing)} not executed - no points awarded for them."
    return CategoryScore(
        id=category.id,
        label=category.label,
        source=category.source,
        points_possible=category.points,
        points_earned=earned,
        total=total,
        passed=passed,
        executed=executed,
        complete=complete,
        failed_items=failed,
        not_executed_items=missing,
        explanation=explanation,
    )


def score(
    config: GradingConfig,
    test_outcomes: dict[str, Outcome] | None,
    integrity_outcomes: dict[str, Outcome] | None,
) -> ScoreResult:
    """Score a run. Pass ``None`` for a source that was not executed at all."""
    for outcome in list((test_outcomes or {}).values()) + list((integrity_outcomes or {}).values()):
        if outcome.outcome not in OUTCOMES:
            raise ValueError(f"unknown outcome {outcome.outcome!r} for {outcome.id}")
    categories = [
        _score_category(c, test_outcomes if c.source == "tests" else integrity_outcomes) for c in config.categories
    ]
    expected = set(config.test_ids())
    unexpected = sorted(set(test_outcomes or {}) - expected)
    total = round(sum(c.points_earned for c in categories), 2)
    return ScoreResult(
        total=min(total, config.max_score),
        max_score=config.max_score,
        complete=all(c.complete for c in categories),
        categories=categories,
        unexpected_tests=unexpected,
    )
