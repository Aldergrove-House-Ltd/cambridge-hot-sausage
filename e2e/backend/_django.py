"""Boot Django against the E2E database (settings come from the environment
that scripts/backend.mjs or tests/helpers/backend.ts provides)."""

import os
import sys
from pathlib import Path

E2E_DIR = Path(__file__).resolve().parents[1]
SERVER_DIR = E2E_DIR.parent / "server"

if not os.environ.get("SQLITE_PATH", "").startswith(str(E2E_DIR)):
    # Never let a fixture script open the developer's database.
    sys.exit("refusing to run: SQLITE_PATH is not inside e2e/.state")

sys.path.insert(0, str(SERVER_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()
