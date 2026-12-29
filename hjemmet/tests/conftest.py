import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx
import pytest

os.environ.setdefault("TZ", "Europe/Copenhagen")
HERE = Path(__file__).parent

from hjemmet import config, recipes  # noqa: E402
from hjemmet.db import migrate, pool  # noqa: E402
from hjemmet.home import Home  # noqa: E402


def serve(command, url, **env):
    p = subprocess.Popen([sys.executable, *command], env=os.environ | env)
    for _ in range(200):
        try:
            httpx.get(url)
            return p
        except httpx.HTTPError:
            time.sleep(0.05)
    p.kill()
    raise RuntimeError(f"{command} did not start")


@pytest.fixture(scope="session")
def database():
    pool.open(wait=True, timeout=20)
    migrate()
    migrate()  # a second start changes nothing
    yield pool
    pool.close()


@pytest.fixture(scope="session")
def recipe_api():
    """The real recipe-api, with made-up recipes."""
    p = serve([HERE.parents[1] / "recipe-api" / "server.py"], "http://127.0.0.1:9001/healthz",
              PORT="9001", RECIPES_DIR=str(HERE / "recipes"))
    yield "http://127.0.0.1:9001/mcp"
    p.kill()


@pytest.fixture(autouse=True)
def clean(database, recipe_api):
    config.RECIPES_URL = recipe_api
    recipes.forget()
    with database.connection() as c:
        c.execute("TRUNCATE dinner, mark, extra, session RESTART IDENTITY")
        c.execute("UPDATE household SET settings = '{}'")


@pytest.fixture
def at(database):
    """The app as it is at a given time: at("2027-01-06 12:00")."""
    with database.connection() as c:
        yield lambda when: Home(c, datetime.fromisoformat(when).replace(tzinfo=config.TZ))
