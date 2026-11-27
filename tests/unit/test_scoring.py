from __future__ import annotations

import pytest

from app.core.exceptions import TaskConfigError
from app.grading.scoring import Outcome, parse_grading_config, score


def _config(**overrides):
    raw = {
        "max_score": 100,
        "categories": [
            {"id": "a", "label": "A", "points": 60, "source": "tests", "tests": ["t.py::a1", "t.py::a2", "t.py::a3"]},
            {"id": "b", "label": "B", "points": 35, "source": "tests", "tests": ["t.py::b1"]},
            {"id": "i", "label": "I", "points": 5, "source": "integrity", "checks": ["c1", "c2"]},
        ],
    }
    raw.update(overrides)
    return parse_grading_config(raw)


def _outcomes(mapping):
    return {k: Outcome(k, v) for k, v in mapping.items()}


ALL_TESTS = ["t.py::a1", "t.py::a2", "t.py::a3", "t.py::b1"]


def test_all_passing_scores_exactly_max():
    result = score(_config(), _outcomes(dict.fromkeys(ALL_TESTS, "passed")), _outcomes({"c1": "passed", "c2": "passed"}))
    assert result.total == 100
    assert result.complete and result.resolved


def test_partial_credit_is_proportional():
    tests = dict.fromkeys(ALL_TESTS, "passed") | {"t.py::a1": "failed", "t.py::b1": "error"}
    result = score(_config(), _outcomes(tests), _outcomes({"c1": "passed", "c2": "failed"}))
    by_id = {c.id: c for c in result.categories}
    assert by_id["a"].points_earned == 40.0
    assert by_id["b"].points_earned == 0
    assert by_id["i"].points_earned == 2.5
    assert result.total == 42.5
    assert result.complete and not result.resolved
    assert by_id["a"].failed_items == ["t.py::a1"]


def test_not_executed_tests_earn_nothing_and_mark_incomplete():
    result = score(_config(), _outcomes({"t.py::a1": "passed"}), _outcomes({"c1": "passed", "c2": "passed"}))
    by_id = {c.id: c for c in result.categories}
    assert by_id["a"].points_earned == 20.0
    assert by_id["a"].not_executed_items == ["t.py::a2", "t.py::a3"]
    assert by_id["b"].points_earned == 0
    assert not result.complete
    assert "not executed" in by_id["b"].explanation


def test_no_test_run_at_all_scores_only_executed_sources():
    result = score(_config(), None, None)
    assert result.total == 0
    assert not result.complete


def test_skipped_tests_earn_nothing():
    tests = dict.fromkeys(ALL_TESTS, "skipped")
    assert score(_config(), _outcomes(tests), _outcomes({"c1": "passed", "c2": "passed"})).total == 5


def test_unexpected_tests_are_reported_not_scored():
    tests = dict.fromkeys(ALL_TESTS, "passed") | {"t.py::extra": "passed"}
    result = score(_config(), _outcomes(tests), _outcomes({"c1": "passed", "c2": "passed"}))
    assert result.unexpected_tests == ["t.py::extra"]
    assert result.total == 100


def test_unknown_outcome_is_rejected():
    with pytest.raises(ValueError):
        score(_config(), _outcomes({"t.py::a1": "weird"}), None)


@pytest.mark.parametrize(
    "categories, message",
    [
        ([{"id": "a", "label": "A", "points": 90, "source": "tests", "tests": ["x"]}], "sum to"),
        ([{"id": "a", "label": "A", "points": 100, "source": "magic", "tests": ["x"]}], "unknown source"),
        ([{"id": "a", "label": "A", "points": 100, "source": "tests", "tests": []}], "has no"),
        (
            [
                {"id": "a", "label": "A", "points": 50, "source": "tests", "tests": ["x"]},
                {"id": "b", "label": "B", "points": 50, "source": "tests", "tests": ["x"]},
            ],
            "more than once",
        ),
        (
            [
                {"id": "a", "label": "A", "points": 50, "source": "tests", "tests": ["x"]},
                {"id": "a", "label": "B", "points": 50, "source": "tests", "tests": ["y"]},
            ],
            "duplicate category",
        ),
        ([{"id": "a", "label": "A", "points": -100, "source": "tests", "tests": ["x"]}], "positive"),
    ],
)
def test_invalid_configs_are_rejected(categories, message):
    with pytest.raises(TaskConfigError, match=message):
        parse_grading_config({"max_score": 100, "categories": categories})


def test_real_task_rubric_totals_100(task):
    assert sum(c.points for c in task.grading.categories) == 100
    assert task.grading.max_score == 100
    assert len(task.grading.test_ids()) == 28
