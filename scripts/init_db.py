"""Create the BugBench database schema: python -m scripts.init_db"""

from __future__ import annotations

import sys

from app.core.config import ensure_directories, load_settings
from app.database.database import Database


def main() -> int:
    settings = load_settings()
    ensure_directories(settings)
    database = Database(settings.database_url)
    database.init_schema()
    database.ping()
    database.dispose()
    print(f"database ready: {settings.database_url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
