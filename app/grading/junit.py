"""Parse pytest JUnit XML into per-test outcomes."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from defusedxml import ElementTree as SafeET

from app.grading.scoring import Outcome

MAX_MESSAGE = 2000
# The report is written by a process that runs untrusted code, so treat it as hostile:
# parse with defusedxml (no entity expansion / external entities) and cap its size.
MAX_REPORT_BYTES = 20 * 1024 * 1024


class ReportTooLargeError(ET.ParseError):
    pass


@dataclass
class JUnitResult:
    outcomes: dict[str, Outcome] = field(default_factory=dict)
    collection_errors: list[Outcome] = field(default_factory=list)


def _test_id(classname: str, name: str) -> str | None:
    """``hidden_tests.test_basic`` + ``test_x`` -> ``test_basic.py::test_x``."""
    if not classname:
        return None
    module = classname.split(".")[-1]
    if not module.startswith("test"):
        # Test classes: hidden_tests.test_mod.TestClass -> test_mod.py::TestClass::name
        parts = classname.split(".")
        if len(parts) >= 2 and parts[-2].startswith("test"):
            return f"{parts[-2]}.py::{parts[-1]}::{name}"
        return None
    return f"{module}.py::{name}"


def _message(element: ET.Element) -> str:
    text = (element.get("message") or "").strip()
    body = (element.text or "").strip()
    combined = f"{text}\n{body}".strip() if body and body != text else text
    return combined[:MAX_MESSAGE]


def parse_junit(path: Path) -> JUnitResult:
    """Raises FileNotFoundError / ET.ParseError when the report is missing, corrupt or hostile."""
    if path.stat().st_size > MAX_REPORT_BYTES:
        raise ReportTooLargeError(f"test report exceeds {MAX_REPORT_BYTES} bytes")
    try:
        root = SafeET.parse(path).getroot()
    except ET.ParseError:
        raise
    except Exception as exc:  # defusedxml raises DTDForbidden / EntitiesForbidden etc.
        raise ET.ParseError(f"rejected test report: {exc.__class__.__name__}") from exc
    result = JUnitResult()
    for case in root.iter("testcase"):
        classname = case.get("classname", "")
        name = case.get("name", "")
        duration = float(case.get("time") or 0.0)
        outcome, message = "passed", None
        for tag, label in (("error", "error"), ("failure", "failed"), ("skipped", "skipped")):
            element = case.find(tag)
            if element is not None:
                outcome, message = label, _message(element)
                break
        test_id = _test_id(classname, name)
        record = Outcome(id=test_id or f"{classname}::{name}".strip(":"), outcome=outcome, duration=duration, message=message)
        if test_id is None:
            # pytest reports collection errors as test cases with an empty classname.
            result.collection_errors.append(record)
        elif test_id in result.outcomes and outcome == "error":
            # A passing test whose teardown errors is reported twice; the error wins.
            result.outcomes[test_id] = record
        elif test_id not in result.outcomes:
            result.outcomes[test_id] = record
    return result
