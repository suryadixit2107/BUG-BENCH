from __future__ import annotations

from datetime import datetime

from app.utils.timefmt import to_local


def test_utc_shown_in_ist_by_default(monkeypatch):
    monkeypatch.delenv("BUGBENCH_DISPLAY_UTC_OFFSET", raising=False)
    monkeypatch.delenv("BUGBENCH_DISPLAY_TZ_NAME", raising=False)
    assert to_local("2026-11-27T16:28:35Z") == "27 Nov 2026, 09:58 PM IST"
    assert to_local(datetime(2026, 11, 27, 20, 0)) == "28 Nov 2026, 01:30 AM IST"  # naive = UTC
    assert to_local(None) is None


def test_offset_is_configurable(monkeypatch):
    monkeypatch.setenv("BUGBENCH_DISPLAY_UTC_OFFSET", "+00:00")
    monkeypatch.setenv("BUGBENCH_DISPLAY_TZ_NAME", "UTC")
    assert to_local("2026-11-27T16:28:35Z") == "27 Nov 2026, 04:28 PM UTC"
