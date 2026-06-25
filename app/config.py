"""Central configuration.

Auth and payments are ARCHITECTURED but OFF by default so the app stays open
while you iterate. Flip the env vars to enforce them later (no code changes).

  REQUIRE_AUTH=1     -> every page requires a logged-in user
  REQUIRE_PAYMENT=1  -> the requirements (results) page requires a paid plan
"""

import os
from pathlib import Path

APP_NAME = "CE / UKCA Compliance Assessor"

BASE_DIR = Path(__file__).resolve().parent.parent  # compliance-app/
DB_PATH = BASE_DIR / "compliance.db"
UPLOAD_DIR = BASE_DIR / "uploads"
IMPORT_DIR = BASE_DIR / "imports"

# Toggle entitlements via environment variables.
REQUIRE_AUTH = os.getenv("REQUIRE_AUTH", "0") in ("1", "true", "yes")
REQUIRE_PAYMENT = os.getenv("REQUIRE_PAYMENT", "0") in ("1", "true", "yes")

# In open mode (no auth), all projects belong to this single sentinel user.
DEFAULT_USER_EMAIL = "guest@example.com"
