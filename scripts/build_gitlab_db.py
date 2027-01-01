#!/usr/bin/env python3
"""Build data/gitlab.db from the committed snapshot of GitLab's service catalog."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from aka.gitlab import build_db, get_db_path  # noqa: E402

if __name__ == "__main__":
    counts = build_db()
    print(f"{get_db_path()}: {counts['services']} services, {counts['dependencies']} declared dependencies")
