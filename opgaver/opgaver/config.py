"""Settings from the environment. PostgreSQL's come from libpq's own variables
(PGHOST, PGUSER, PGPASSWORD, PGDATABASE, PGSSLMODE, PGSSLROOTCERT)."""

import os
from pathlib import Path
from zoneinfo import ZoneInfo

# Next to the package, both here and in the image.
VERSION = (Path(__file__).parent.parent / "VERSION").read_text().strip()

TZ = ZoneInfo(os.environ.get("TZ") or "Europe/Copenhagen")

# Where people reach the app, without a trailing slash.
URL = os.environ.get("OPGAVER_URL", "http://localhost:8000").rstrip("/")
SECURE = URL.startswith("https://")

OIDC_ISSUER = os.environ.get("OIDC_ISSUER", "")
OIDC_CLIENT_ID = os.environ.get("OIDC_CLIENT_ID", "opgaver")
OIDC_CLIENT_SECRET = os.environ.get("OIDC_CLIENT_SECRET", "")

# Home Assistant sends the messages to the phones. Without these, none are sent.
HA_URL = os.environ.get("HA_URL", "").rstrip("/")
HA_WEBHOOK_ID = os.environ.get("HA_WEBHOOK_ID", "")

# Pages that may show /skaerm in a frame, such as a Home Assistant dashboard.
FRAME_ANCESTORS = os.environ.get("FRAME_ANCESTORS", "")

# Who may ask through /mcp: MCP_TOKEN_<KEY>, with the person's key from the
# import. Short ones are left out, so an empty value never lets anyone in.
MCP_TOKENS = {k[10:].lower(): v for k, v in os.environ.items() if k.startswith("MCP_TOKEN_") and len(v) >= 32}
