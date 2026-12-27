import json
from contextlib import asynccontextmanager
from pathlib import Path
import threading

from psycopg import errors
from psycopg.types.json import Jsonb
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import auth, claude, config, messages
from .db import migrate, pool
from .house import House, check_settings, settings_of
from .plan import Invalid

STATIC = Path(__file__).parent / "static"
INDEX = (STATIC / "index.html").read_text(encoding="utf-8").replace("{version}", config.VERSION)


class Answer(JSONResponse):
    def render(self, content) -> bytes:
        return json.dumps(content, ensure_ascii=False, default=str).encode()  # str: dates


class Refused(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message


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


def endpoint(handler, who: str):
    """Wraps handler(house, me, body, path) in a transaction. who: person, login or screen."""

    def work(request: Request, body: dict):
        with pool.connection() as conn:
            if who == "screen":
                me = auth.screen_of(conn, request.cookies.get(auth.SCREEN))
                if not me or not me["approved"]:
                    raise Refused(401, "Skærmen er ikke tilknyttet.")
                conn.execute("UPDATE screen SET last_seen = now() WHERE id = %s AND (last_seen IS NULL OR"
                             " last_seen < now() - interval '1 hour')", (me["id"],))
            else:
                me = auth.subject_of(conn, request.cookies.get(auth.SESSION))
                if not me:
                    raise Refused(401, "Log ind igen.")
                if who == "person":
                    row = conn.execute("UPDATE person SET last_seen = now() WHERE subject = %s RETURNING id",
                                       (me,)).fetchone()
                    if not row:
                        raise Refused(403, "Vælg først, hvem du er.")
                    me = row["id"]
            return handler(House(conn), me, body, request.path_params)

    async def call(request: Request):
        try:
            body = {}
            if request.method != "GET":
                # A form on another site cannot set this header.
                if request.headers.get("x-opgaver") != "1":
                    raise Refused(403, "Siden er forældet. Genindlæs den.")
                body = await read(request)
            result = await run_in_threadpool(work, request, body)
        except Refused as e:
            return JSONResponse({"error": e.message}, e.status)
        except Invalid as e:
            return JSONResponse({"error": str(e)}, 409)
        except (KeyError, TypeError, ValueError, errors.DataError) as e:
            print(f"{request.method} {request.url.path}: {type(e).__name__}", flush=True)
            return JSONResponse({"error": "Det kunne ikke læses. Prøv igen."}, 400)
        return Answer(result)

    return call


# -- who am I ----------------------------------------------------------------

def me(h: House, subject, body, path):
    mine = next((p for p in h.people.values() if p["subject"] == subject), None)
    people = [{"id": p["id"], "name": p["name"], "free": p["subject"] is None} for p in h.people.values()]
    return {"me": mine and mine["id"], "people": people, "settings": mine and settings_of(mine)}


def claim(h: House, subject, body, path):
    if any(p["subject"] == subject for p in h.people.values()):
        raise Invalid("Du er allerede valgt.")
    if not h.one("UPDATE person SET subject = %s WHERE id = %s AND subject IS NULL RETURNING id", subject, int(body["id"])):
        raise Invalid("Den person er allerede taget i brug.")
    return me(House(h.conn), subject, body, path)


def sign_out_everywhere(h: House, subject, body, path):
    h.conn.execute("DELETE FROM session WHERE subject = %s", (subject,))
    return {}


# -- the day -----------------------------------------------------------------

def today(h, pid, body, path):
    return h.today_for(pid)


def act(h: House, pid, body, path):
    oid, action = path["id"], path["action"]
    if action == "done":
        h.complete(pid, oid)
    elif action == "reopen":
        h.reopen(oid)
    elif action == "time":
        h.done_at(oid, bool(body["yesterday"]), body["at"])
    elif action == "start":
        h.start(oid)
    elif action == "step":
        h.step(oid, int(body["index"]), bool(body["done"]))
    elif action == "answer":
        h.answer(pid, oid, str(body["reason"])[:100], bool(body.get("skip")))
    elif action == "later":
        h.later(pid, oid, int(body["days"]))
    elif action == "skip":
        h.skip(pid, oid)
    elif action == "swap":
        h.one_more(pid, oid)
    elif action == "offer":
        h.offer(pid, h.occ(oid))
    elif action == "take":
        h.take(pid, oid)
        h.pick(pid, oid)
    elif action == "thanks":
        h.thank(pid, oid)
    else:
        raise Refused(404, "Den handling findes ikke.")
    return h.today_for(pid)


def low(h: House, pid, body, path):
    h.set_low(pid, bool(body["low"]))
    return h.today_for(pid)


def more(h: House, pid, body, path):
    h.one_more(pid)
    return h.today_for(pid)


def reply(h: House, pid, body, path):
    h.reply(pid, path["id"], bool(body["yes"]))
    return h.today_for(pid)


def medicine(h: House, pid, body, path):
    if "at" in body:
        h.medicine_time(pid, body["at"])
    else:
        h.mark_medicine(pid, bool(body["marked"]))
    return h.today_for(pid)


# -- tasks and the week ------------------------------------------------------

def view(h: House, pid, body, path):
    return {"rooms": h.rooms(), "path": h.path()} | h.calendar()


def tasks(h: House, pid, body, path):
    return {"tasks": h.tasks(), "asked": [r["task_id"] for r in h.all(
        "SELECT task_id FROM offer WHERE occurrence_id IS NULL AND accepted IS NULL")]}


def save_task(h: House, pid, body, path):
    tid = h.save_task(pid, body, path.get("id"))
    if "level" in body:
        h.set_effort(pid, tid, body["level"], body["minutes"])
    return tasks(h, pid, body, path) | {"id": tid}


def set_effort(h: House, pid, body, path):
    h.set_effort(pid, path["id"], body["level"], body["minutes"])
    return tasks(h, pid, body, path)


def set_owner(h: House, pid, body, path):
    owner = body["owner"]
    result = h.set_owner(pid, path["id"], owner if owner is None else int(owner), bool(body.get("together")))
    return tasks(h, pid, body, path) | {"result": result}


def archive(h: House, pid, body, path):
    h.archive(path["id"])
    return tasks(h, pid, body, path)


def add_to_today(h: House, pid, body, path):
    h.add_to_today(pid, path["id"])
    return h.today_for(pid)


def week(h: House, pid, body, path):
    return h.week() | {"always": h.always(pid)}


def review(h: House, pid, body, path):
    h.save_review(body.get("discussions"), body.get("note"))
    return week(h, pid, body, path)


# -- settings ----------------------------------------------------------------

def settings(h: House, pid, body, path):
    return {"settings": settings_of(h.people[pid]), "always": h.always(pid)[pid],
            "away": h.all("SELECT weekday, weeks, daypart, label FROM away WHERE person_id = %s ORDER BY id", pid),
            "screens": h.all("SELECT id, name, to_char(last_seen, 'DD.MM.YYYY') AS last_seen FROM screen WHERE approved"
                             " ORDER BY id"),
            "messages_ready": bool(config.HA_URL and config.HA_WEBHOOK_ID)}


def save_settings(h: House, pid, body, path):
    if "away" in body:
        h.save_away(pid, body["away"])
    new = check_settings(body.get("settings", {}), settings_of(h.people[pid]))
    h.conn.execute("UPDATE person SET settings = %s WHERE id = %s", (Jsonb(new), pid))
    return settings(House(h.conn), pid, body, path)


def always(h: House, pid, body, path):
    return {"always": h.always(pid)[pid]}


def save_always(h: House, pid, body, path):
    h.save_always(pid, body, path.get("id"))
    return always(h, pid, body, path)


def remove_always(h: House, pid, body, path):
    h.remove_always(pid, path["id"])
    return always(h, pid, body, path)


def approve_screen(h: House, pid, body, path):
    if not h.one("UPDATE screen SET approved = true, code = NULL, name = %s WHERE code = %s AND NOT approved"
                 " AND created_at > now() - interval '10 minutes' RETURNING id",
                 str(body.get("name") or "Skærm").strip()[:40], str(body["code"]).replace(" ", "")):
        raise Invalid("Koden passer ikke. Tjek tallene på skærmen.")
    return settings(h, pid, body, path)


def remove_screen(h: House, pid, body, path):
    h.conn.execute("DELETE FROM screen WHERE id = %s", (path["id"],))
    return settings(h, pid, body, path)


# -- the shared screen -------------------------------------------------------

def screen(h: House, scr, body, path):
    return h.screen()


def screen_done(h: House, scr, body, path):
    if body["done"]:
        h.complete(h.occ(path["id"])["owner_id"], path["id"])
    else:
        h.reopen(path["id"])
    return h.screen()


def screen_medicine(h: House, scr, body, path):
    """A tap on a name: show, mark or undo. Marking twice keeps the first time."""
    pid = int(body["person"])
    s = settings_of(h.people[pid])["medicine"] if pid in h.people else None
    if not s or not s["on"] or s["share"] == "never":  # anyone can tap here, the other one too
        raise Invalid("Det er ikke slået til.")
    if body["action"] in ("mark", "undo"):
        h.mark_medicine(pid, body["action"] == "mark")
    return h.screen() | {"shown": {"person": pid, "at": h.medicine_at(pid)}}


def _pair(token):
    with pool.connection() as conn:
        found = auth.screen_of(conn, token)
        if found:
            return None, {"approved": found["approved"], "code": found["code"]}
        token, code = auth.pair_screen(conn)
        return token, {"approved": False, "code": code}


async def pair(request: Request):
    if request.headers.get("x-opgaver") != "1":
        return JSONResponse({"error": "Siden er forældet. Genindlæs den."}, 403)
    try:
        token, answer = await run_in_threadpool(_pair, request.cookies.get(auth.SCREEN))
    except auth.TooMany:
        return JSONResponse({"error": "For mange skærme venter. Prøv igen om ti minutter."}, 429)
    response = JSONResponse(answer)
    if token:
        auth.set_cookie(response, auth.SCREEN, token, auth.SCREEN_DAYS * 86400)
    return response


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


def _finish(cookie, state, code) -> tuple[str, bool]:
    claims = auth.finish(cookie, state, code)
    with pool.connection() as conn:
        known = auth.recognise(conn, claims)
        return auth.open_session(conn, claims["sub"]), known


async def login_return(request: Request):
    q = request.query_params
    try:
        token, known = await run_in_threadpool(_finish, request.cookies.get(auth.LOGIN), q.get("state"), q.get("code"))
    except Exception as e:
        print(f"sign-in failed: {e!r} {q.get('error', '')[:80]!r}", flush=True)
        return RedirectResponse("/?login=fejl", 303)
    # The page signs in again when it does not know the person, unless that just happened.
    response = RedirectResponse("/" if known else "/?login=ukendt", 303)
    auth.set_cookie(response, auth.SESSION, token, auth.SESSION_DAYS * 86400)
    response.delete_cookie(auth.LOGIN, path="/", secure=config.SECURE, httponly=True, samesite="lax")
    return response


def _sign_out(token):
    with pool.connection() as conn:
        auth.close_session(conn, token)


async def sign_out(request: Request):
    """Signs out this browser only."""
    if request.headers.get("x-opgaver") != "1":
        return JSONResponse({"error": "Siden er forældet. Genindlæs den."}, 403)
    await run_in_threadpool(_sign_out, request.cookies.get(auth.SESSION))
    response = JSONResponse({})
    response.delete_cookie(auth.SESSION, path="/", secure=config.SECURE, httponly=True, samesite="lax")
    return response


async def page(request: Request):
    return HTMLResponse(INDEX)


async def screen_page(request: Request):
    return FileResponse(STATIC / "skaerm.html")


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
    """Security headers on every answer. Only the shared screen may be framed."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        framed = config.FRAME_ANCESTORS if scope["path"] == "/skaerm" else ""
        extra = [(k.encode(), v.encode()) for k, v in {
            "content-security-policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:;"
                                       " connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'self';"
                                       f" frame-ancestors {framed or chr(39) + 'none' + chr(39)}",
            "x-content-type-options": "nosniff", "referrer-policy": "same-origin",
            "cache-control": "no-store" if scope["path"].startswith(("/api/", "/login", "/mcp")) else "no-cache",
        }.items()]

        async def with_headers(message):
            if message["type"] == "http.response.start":
                names = {k for k, _ in extra}
                message["headers"] = [h for h in message["headers"] if h[0].lower() not in names] + extra
            await send(message)

        await self.app(scope, receive, with_headers)


def route(path, get=None, post=None, who="person"):
    return [Route(path, endpoint(fn, who), methods=[m]) for m, fn in (("GET", get), ("POST", post)) if fn]


@asynccontextmanager
async def lifespan(app):
    await run_in_threadpool(pool.open, wait=True, timeout=60)
    await run_in_threadpool(migrate)
    stop = threading.Event()
    if config.HA_URL and config.HA_WEBHOOK_ID:
        threading.Thread(target=messages.loop, args=(stop,), daemon=True).start()
    else:
        print("no messages: HA_URL and HA_WEBHOOK_ID are not set", flush=True)
    async with claude.door.open():
        yield
    stop.set()
    await run_in_threadpool(pool.close)


app = Headers(Starlette(lifespan=lifespan, routes=[
    Route("/", page), Route("/skaerm", screen_page), Route("/healthz", health), Route("/readyz", ready),
    Route("/login", login), Route("/login/retur", login_return),
    *route("/api/me", get=me, who="login"),
    *route("/api/me/claim", post=claim, who="login"),
    Route("/api/sign-out", sign_out, methods=["POST"]),
    *route("/api/me/sign-out", post=sign_out_everywhere, who="login"),
    *route("/api/today", get=today),
    *route("/api/today/low", post=low),
    *route("/api/today/more", post=more),
    *route("/api/occurrence/{id:int}/{action}", post=act),
    *route("/api/offer/{id:int}", post=reply),
    *route("/api/medicine", post=medicine),
    *route("/api/view", get=view),
    *route("/api/tasks", get=tasks, post=save_task),
    *route("/api/tasks/{id:int}", post=save_task),
    *route("/api/tasks/{id:int}/effort", post=set_effort),
    *route("/api/tasks/{id:int}/owner", post=set_owner),
    *route("/api/tasks/{id:int}/archive", post=archive),
    *route("/api/tasks/{id:int}/today", post=add_to_today),
    *route("/api/week", get=week, post=review),
    *route("/api/settings", get=settings, post=save_settings),
    *route("/api/always", get=always, post=save_always),
    *route("/api/always/{id:int}", post=save_always),
    *route("/api/always/{id:int}/remove", post=remove_always),
    *route("/api/screens", post=approve_screen),
    *route("/api/screens/{id:int}/remove", post=remove_screen),
    Route("/api/screen/pair", pair, methods=["POST"]),
    *route("/api/screen", get=screen, who="screen"),
    *route("/api/screen/occurrence/{id:int}", post=screen_done, who="screen"),
    *route("/api/screen/medicine", post=screen_medicine, who="screen"),
    Route("/mcp", claude.door),
    Mount("/static", StaticFiles(directory=STATIC)),
]))
