"""The recipes, amounts and prices, from recipe-api's MCP endpoint.

Its answers are plain JSON and every request stands alone, so a POST is all it
takes.
"""

import json
import threading
import time

import httpx

from . import config

KEEP = 300  # seconds; new recipes only come when recipe-api restarts


class Unavailable(Exception):
    pass


def call(tool: str, **arguments):
    try:
        r = httpx.post(config.RECIPES_URL, timeout=httpx.Timeout(10, connect=3), headers={"accept": "application/json, text/event-stream"}, json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}})
        result = r.raise_for_status().json()["result"]
        if result.get("isError"):
            raise ValueError(result["content"][0]["text"])
        # A list comes as {"result": [...]}, and a tool that only says "dict" as JSON in the text.
        found = result.get("structuredContent")
        return json.loads(result["content"][0]["text"]) if found is None else found["result"]
    except (httpx.HTTPError, httpx.InvalidURL, KeyError, IndexError, TypeError, ValueError) as e:
        print(f"recipe-api: {tool}: {e!r}"[:300], flush=True)
        raise Unavailable from None


_lock = threading.Lock()
_all: list[dict] = []
_read_at = float("-inf")


def everything() -> list[dict]:
    """A summary of every recipe. An old one is better than none."""
    global _all, _read_at
    with _lock:
        if time.monotonic() - _read_at > KEEP:
            try:
                _all = call("search_recipes", limit=10000)
                _read_at = time.monotonic()
            except Unavailable:
                if not _all:
                    raise
        return _all


def forget() -> None:
    global _all, _read_at
    with _lock:
        _all, _read_at = [], float("-inf")


def find(rid: str) -> dict | None:
    return next((r for r in everything() if r["id"] == rid), None)


def of(dinner: dict | None) -> dict | None:
    """The recipe of a dinner, if it has one. The ids are new after every export
    from the recipe manager, so without the id the name decides."""
    if not dinner or not dinner["recipe"]:
        return None
    return find(dinner["recipe"]) or next((r for r in everything() if r["name"] == dinner["title"]), None)


def links(recipe: dict) -> dict:
    return {k: recipe.get(k) for k in ("link", "app_link")}


def with_link(dinner: dict | None) -> dict | None:
    """The dinner with a link that opens the recipe in the recipe manager, when there is one."""
    if not dinner:
        return None
    try:
        found = of(dinner)
    except Unavailable:
        found = None
    return dinner | {"recipe": found["id"] if found else dinner["recipe"], **links(found or {})}
