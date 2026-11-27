"""Display timestamps in local time (IST by default).

Everything is stored in UTC. India has no DST, so a fixed offset is enough and
avoids needing the tzdata package on Windows. Override with
BUGBENCH_DISPLAY_UTC_OFFSET (e.g. "+00:00") and BUGBENCH_DISPLAY_TZ_NAME.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta, timezone


def display_timezone() -> timezone:
    raw = os.environ.get("BUGBENCH_DISPLAY_UTC_OFFSET", "+05:30").strip()
    name = os.environ.get("BUGBENCH_DISPLAY_TZ_NAME", "IST")
    try:
        sign = -1 if raw.startswith("-") else 1
        hours, minutes = raw.lstrip("+-").split(":")
        offset = timedelta(hours=int(hours), minutes=int(minutes)) * sign
    except ValueError:
        offset, name = timedelta(hours=5, minutes=30), "IST"
    return timezone(offset, name)


def to_local(value: datetime | str | None) -> str | None:
    """'2026-11-27T16:28:35Z' -> '27 Nov 2026, 09:58 PM IST'."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    tz = display_timezone()
    return value.astimezone(tz).strftime("%d %b %Y, %I:%M %p ") + tz.tzname(None)
