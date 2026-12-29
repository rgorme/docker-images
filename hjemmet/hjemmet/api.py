import json
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path

from psycopg import errors
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import auth, config, recipes
from .db import migrate, pool
from .home import Home, Invalid, monday_of

STATIC = Path(__file__).parent / "static"
INDEX = (STATIC / "index.html").read_text(encoding="utf-8").replace("{version}", config.VERSION)


class Answer(JSONResponse):
    def render(self, content) -> bytes:
        return json.dumps(content, ensure_ascii=False, default=str).encode()  # str: dates


class Refused(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message


STALE = "Siden er forældet. Genindlæs den."


async def read(request: Request) -> dict:
    """The body as a dict. Counted while it arrives, as a length need not be given."""
    raw = b""
    async for part in request.stream():
        raw += part
        if len(raw) > 65536:
            raise Refused(413, "Det er for meget på én gang.")
    body = json.loads(raw or b"{}")
    if not isinstance(body, dict):
        raise ValueError
    return body


def endpoint(handler):
    """Wraps handler(home, body, path) in a transaction, for someone signed in."""

    def work(request: Request, body: dict):
        with pool.connection() as conn:
            if not auth.signed_in(conn, request.cookies.get(auth.SESSION)):
                raise Refused(401, "Log ind igen.")
            path = {k: date.fromisoformat(v) if k in ("day", "monday") else v for k, v in request.path_params.items()}
            if "monday" in path:
                path["monday"] = monday_of(path["monday"])
            return handler(Home(conn), body, path)

    async def call(request: Request):
        try:
            body = {}
            if request.method != "GET":
                # A form on another site cannot set this header.
                if request.headers.get("x-hjemmet") != "1":
                    raise Refused(403, STALE)
                body = await read(request)
            result = await run_in_threadpool(work, request, body)
        except Refused as e:
            return JSONResponse({"error": e.message}, e.status)
        except Invalid as e:
            return JSONResponse({"error": str(e)}, 409)
        except recipes.Unavailable:
            return JSONResponse({"error": "Opskrifterne svarer ikke lige nu. Prøv igen om lidt."}, 503)
        except (KeyError, TypeError, ValueError, OverflowError, errors.DataError) as e:
            print(f"{request.method} {request.url.path}: {type(e).__name__}", flush=True)
            return JSONResponse({"error": "Det kunne ikke læses. Prøv igen."}, 400)
        return Answer(result)

    return call


# -- dinners -----------------------------------------------------------------

def today(h: Home, body, path):
    return {"date": h.today, "dinner": recipes.with_link(h.dinner(h.today)),
            "tomorrow": h.dinner(h.today + timedelta(days=1)),
            "monday": h.coming_monday(), "opgaver": config.OPGAVER_URL}


def shown(week: dict) -> dict:
    return week | {"days": [d | {"dinner": recipes.with_link(d["dinner"])} for d in week["days"]]}


def week(h: Home, body, path):
    return shown(h.week(path.get("monday") or h.coming_monday()))


def fill(h: Home, body, path):
    h.fill(path["monday"])
    return week(h, body, path)


def set_day(h: Home, body, path):
    h.set_dinner(path["day"], body.get("recipe"), body.get("title"))
    return shown(h.week(monday_of(path["day"])))


def swap_day(h: Home, body, path):
    h.swap(path["day"])
    return shown(h.week(monday_of(path["day"])))


# -- recipes -----------------------------------------------------------------

def all_recipes(h: Home, body, path):
    s = h.settings()
    return {"recipes": [{k: r[k] for k in ("id", "name", "minutes", "tags", "favorite")}
                        | {"avoid": h.avoided(r, s), "link": r.get("link")} for r in recipes.everything()]}


def recipe(h: Home, body, path):
    if not recipes.find(path["id"]):
        raise Invalid("Opskriften findes ikke længere.")
    return recipes.call("get_recipe", id=path["id"])


# -- the list ----------------------------------------------------------------

def order(h: Home, body, path):
    return h.order(path.get("monday") or h.coming_monday())


def mark(h: Home, body, path):
    h.mark(path["monday"], str(body["name"]), str(body["amount"]), body.get("state"))
    return order(h, body, path)


def always(h: Home, body, path):
    h.set_always(str(body["name"]), bool(body["always"]))
    return order(h, body, path)


def extra(h: Home, body, path):
    if "id" in path:
        h.buy_extra(path["id"], bool(body["bought"]))
    else:
        h.add_extra(str(body["title"]))
    return {}


# -- settings ----------------------------------------------------------------

def settings(h: Home, body, path):
    try:
        found = recipes.everything()
    except recipes.Unavailable:
        found = []
    return {"settings": h.settings(), "tags": sorted({t for r in found for t in r["tags"]}),
            "ingredients": sorted({i for r in found for i in r["ingredients"]})}


def save_settings(h: Home, body, path):
    h.save_settings(body)
    return settings(h, body, path)


# -- pages and sign-in -------------------------------------------------------

async def login(request: Request):
    try:
        url, cookie = await run_in_threadpool(auth.begin)
    except Exception as e:
        print(f"sign-in: the provider did not answer: {e!r}", flush=True)
        return PlainTextResponse("Login svarer ikke lige nu. Prøv igen om lidt.", 502)
    response = RedirectResponse(url, 303)
    auth.set_cookie(response, auth.LOGIN, cookie, 600)
    return response


def _finish(cookie, state, code) -> str:
    auth.finish(cookie, state, code)
    with pool.connection() as conn:
        return auth.open_session(conn)


async def login_return(request: Request):
    q = request.query_params
    try:
        token = await run_in_threadpool(_finish, request.cookies.get(auth.LOGIN), q.get("state"), q.get("code"))
    except Exception as e:
        print(f"sign-in failed: {e!r} {q.get('error', '')[:80]!r}", flush=True)
        return RedirectResponse("/?login=fejl", 303)
    # "ok" keeps the page from signing in over and over if the cookie does not stick.
    response = RedirectResponse("/?login=ok", 303)
    auth.set_cookie(response, auth.SESSION, token, auth.SESSION_DAYS * 86400)
    response.delete_cookie(auth.LOGIN, path="/", secure=config.SECURE, httponly=True, samesite="lax")
    return response


def _sign_out(token):
    with pool.connection() as conn:
        auth.close_session(conn, token)


async def sign_out(request: Request):
    if request.headers.get("x-hjemmet") != "1":
        return JSONResponse({"error": STALE}, 403)
    await run_in_threadpool(_sign_out, request.cookies.get(auth.SESSION))
    response = JSONResponse({})
    response.delete_cookie(auth.SESSION, path="/", secure=config.SECURE, httponly=True, samesite="lax")
    return response


async def page(request: Request):
    return HTMLResponse(INDEX)


def _ready():
    with pool.connection(timeout=3) as conn:
        conn.execute("SELECT 1")


async def health(request: Request):
    return PlainTextResponse("ok")


async def ready(request: Request):
    try:
        await run_in_threadpool(_ready)
    except Exception:
        return PlainTextResponse("no database", 503)
    return PlainTextResponse("ok")


class Headers:
    """Security headers on every answer."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        extra = [(k.encode(), v.encode()) for k, v in {
            "content-security-policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:;"
                                       " connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'self';"
                                       " frame-ancestors 'none'",
            "x-content-type-options": "nosniff", "referrer-policy": "same-origin",
            "cache-control": "no-store" if scope["path"].startswith(("/api/", "/login")) else "no-cache",
        }.items()]

        async def with_headers(message):
            if message["type"] == "http.response.start":
                names = {k for k, _ in extra}
                message["headers"] = [h for h in message["headers"] if h[0].lower() not in names] + extra
            await send(message)

        await self.app(scope, receive, with_headers)


def route(path, get=None, post=None):
    return [Route(path, endpoint(fn), methods=[m]) for m, fn in (("GET", get), ("POST", post)) if fn]


@asynccontextmanager
async def lifespan(app):
    await run_in_threadpool(pool.open, wait=True, timeout=60)
    await run_in_threadpool(migrate)
    yield
    await run_in_threadpool(pool.close)


app = Headers(Starlette(lifespan=lifespan, routes=[
    Route("/", page), Route("/healthz", health), Route("/readyz", ready),
    Route("/login", login), Route("/login/retur", login_return),
    Route("/api/sign-out", sign_out, methods=["POST"]),
    *route("/api/today", get=today),
    *route("/api/week", get=week),
    *route("/api/week/{monday}", get=week),
    *route("/api/week/{monday}/fill", post=fill),
    *route("/api/day/{day}", post=set_day),
    *route("/api/day/{day}/swap", post=swap_day),
    *route("/api/recipes", get=all_recipes),
    *route("/api/recipes/{id}", get=recipe),
    *route("/api/order", get=order),
    *route("/api/order/{monday}", get=order),
    *route("/api/order/{monday}/mark", post=mark),
    *route("/api/order/{monday}/always", post=always),
    *route("/api/extra", post=extra),
    *route("/api/extra/{id:int}", post=extra),
    *route("/api/settings", get=settings, post=save_settings),
    Mount("/static", StaticFiles(directory=STATIC)),
]))
