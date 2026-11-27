from __future__ import annotations

import pytest

from app.grading.junit import parse_junit

SAMPLE = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="6">
  <testcase classname="hidden_tests.test_basic" name="test_ok" time="0.01"/>
  <testcase classname="hidden_tests.test_basic" name="test_bad" time="0.02">
    <failure message="assert 1 == 2">long traceback</failure>
  </testcase>
  <testcase classname="hidden_tests.test_basic" name="test_err" time="0.0">
    <error message="fixture failed">trace</error>
  </testcase>
  <testcase classname="hidden_tests.test_basic" name="test_skip" time="0.0">
    <skipped message="skip"/>
  </testcase>
  <testcase classname="hidden_tests.test_mod" name="test_param[a-1]" time="0.1"/>
  <testcase classname="" name="hidden_tests.test_broken" time="0">
    <error message="collection failure">SyntaxError</error>
  </testcase>
</testsuite></testsuites>
"""


def test_parse_outcomes(tmp_path):
    path = tmp_path / "junit.xml"
    path.write_text(SAMPLE)
    result = parse_junit(path)
    outcomes = {k: v.outcome for k, v in result.outcomes.items()}
    assert outcomes == {
        "test_basic.py::test_ok": "passed",
        "test_basic.py::test_bad": "failed",
        "test_basic.py::test_err": "error",
        "test_basic.py::test_skip": "skipped",
        "test_mod.py::test_param[a-1]": "passed",
    }
    assert "assert 1 == 2" in result.outcomes["test_basic.py::test_bad"].message
    assert len(result.collection_errors) == 1
    assert "collection failure" in result.collection_errors[0].message


def test_teardown_error_overrides_pass(tmp_path):
    path = tmp_path / "junit.xml"
    path.write_text(
        '<testsuite><testcase classname="x.test_a" name="test_t"/>'
        '<testcase classname="x.test_a" name="test_t"><error message="teardown"/></testcase></testsuite>'
    )
    assert parse_junit(path).outcomes["test_a.py::test_t"].outcome == "error"


def test_hostile_report_rejected(tmp_path):
    import xml.etree.ElementTree as ET

    path = tmp_path / "junit.xml"
    path.write_text(
        '<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;">]>'
        '<testsuite><testcase classname="x.test_a" name="&lol2;"/></testsuite>'
    )
    with pytest.raises(ET.ParseError, match="rejected"):
        parse_junit(path)


def test_oversized_report_rejected(tmp_path, monkeypatch):
    import xml.etree.ElementTree as ET

    monkeypatch.setattr("app.grading.junit.MAX_REPORT_BYTES", 10)
    path = tmp_path / "junit.xml"
    path.write_text(SAMPLE)
    with pytest.raises(ET.ParseError, match="exceeds"):
        parse_junit(path)


def test_corrupt_report_raises(tmp_path):
    import xml.etree.ElementTree as ET

    path = tmp_path / "junit.xml"
    path.write_text("<testsuite><testcase")
    with pytest.raises(ET.ParseError):
        parse_junit(path)
