from importlib import resources

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

pool = ConnectionPool("", min_size=1, max_size=6, open=False, timeout=10,
                      check=ConnectionPool.check_connection,
                      kwargs={"row_factory": dict_row, "application_name": "hjemmet"})

LOCK = 0x686A656D  # "hjem": one migration at a time


def migrate() -> None:
    files = sorted((f for f in resources.files("hjemmet.schema").iterdir() if f.name.endswith(".sql")),
                   key=lambda f: f.name)
    with pool.connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK,))
        conn.execute("CREATE TABLE IF NOT EXISTS schema_version (name text PRIMARY KEY)")
        have = {r["name"] for r in conn.execute("SELECT name FROM schema_version")}
        for f in files:
            if f.name not in have:
                conn.execute(f.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO schema_version VALUES (%s)", (f.name,))
                print(f"migrated {f.name}", flush=True)
