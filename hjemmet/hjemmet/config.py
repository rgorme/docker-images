"""Settings from the environment. PostgreSQL's come from libpq's own variables
(PGHOST, PGUSER, PGPASSWORD, PGDATABASE, PGSSLMODE, PGSSLROOTCERT)."""

import os
from pathlib import Path
from zoneinfo import ZoneInfo

# Next to the package, both here and in the image.
VERSION = (Path(__file__).parent.parent / "VERSION").read_text().strip()

TZ = ZoneInfo(os.environ.get("TZ") or "Europe/Copenhagen")

# Where people reach the app, without a trailing slash.
URL = os.environ.get("HJEMMET_URL", "http://localhost:8000").rstrip("/")
SECURE = URL.startswith("https://")

OIDC_ISSUER = os.environ.get("OIDC_ISSUER", "")
OIDC_CLIENT_ID = os.environ.get("OIDC_CLIENT_ID", "hjemmet")
OIDC_CLIENT_SECRET = os.environ.get("OIDC_CLIENT_SECRET", "")

# The MCP endpoint of recipe-api, where recipes, amounts and prices come from.
RECIPES_URL = os.environ.get("RECIPES_URL", "")

# The task app, linked to at the top of every page. Empty: no link.
OPGAVER_URL = os.environ.get("OPGAVER_URL", "").rstrip("/")
