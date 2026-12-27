"""Sign-in through OpenID Connect (Authentik), and shared screens.

The session is the app's own, so the phone stays signed in for months. Only a
hash of the token is stored.
"""

import base64
import hashlib
import json
import secrets
import threading
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
import jwt

from . import config

SESSION_DAYS = 90
SCREEN_DAYS = 400  # the longest a browser keeps a cookie
PREFIX = "__Host-" if config.SECURE else ""
SESSION, LOGIN, SCREEN = (PREFIX + n for n in ("opgaver", "opgaver-login", "opgaver-screen"))


class SignInFailed(Exception):
    pass


def hashed(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def set_cookie(response, name: str, value: str, seconds: int) -> None:
    response.set_cookie(name, value, max_age=seconds, path="/", secure=config.SECURE, httponly=True, samesite="lax")


# -- OpenID Connect ----------------------------------------------------------

_lock = threading.Lock()
_provider: dict = {}


def provider() -> dict:
    with _lock:
        if not _provider:
            url = config.OIDC_ISSUER.rstrip("/") + "/.well-known/openid-configuration"
            found = httpx.get(url, timeout=10).raise_for_status().json()
            if found["issuer"].rstrip("/") != config.OIDC_ISSUER.rstrip("/"):
                raise SignInFailed("the provider calls itself something else")
            _provider.update(found, keys=jwt.PyJWKClient(found["jwks_uri"], timeout=10))
        return _provider


def begin() -> tuple[str, str]:
    """The provider's URL, and what the login cookie must hold until the return."""
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = urlencode({
        "response_type": "code", "client_id": config.OIDC_CLIENT_ID, "redirect_uri": config.URL + "/login/retur",
        "scope": "openid profile", "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256",
    })
    return f"{provider()['authorization_endpoint']}?{query}", json.dumps([state, nonce, verifier])


def finish(cookie: str | None, state: str | None, code: str | None) -> str:
    """Returns who signed in (the subject)."""
    try:
        expected, nonce, verifier = json.loads(cookie or "")
    except ValueError:
        raise SignInFailed("the login cookie is missing or has expired") from None
    if not state or not code or not secrets.compare_digest(state, expected):
        raise SignInFailed("the state does not match")
    p = provider()
    r = httpx.post(p["token_endpoint"], timeout=10, auth=(config.OIDC_CLIENT_ID, config.OIDC_CLIENT_SECRET), data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": config.URL + "/login/retur",
        "code_verifier": verifier,
    })
    if r.status_code != 200:
        raise SignInFailed(f"the token endpoint answered {r.status_code}")
    try:
        token = r.json()["id_token"]
        claims = jwt.decode(token, p["keys"].get_signing_key_from_jwt(token).key, algorithms=["RS256", "ES256"],
                            audience=config.OIDC_CLIENT_ID, issuer=p["issuer"], leeway=30,
                            options={"require": ["exp", "iat", "sub", "aud", "iss"]})
    except (KeyError, ValueError, jwt.PyJWTError) as e:
        raise SignInFailed(f"the ID token is not valid: {type(e).__name__}") from None
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise SignInFailed("the nonce does not match")
    return claims["sub"]


# -- sessions ----------------------------------------------------------------

def open_session(conn, subject: str) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO session VALUES (%s, %s, %s)",
                 (hashed(token), subject, datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)))
    return token


def subject_of(conn, token: str | None) -> str | None:
    if not token:
        return None
    row = conn.execute("SELECT subject FROM session WHERE token_hash = %s AND expires_at > now()",
                       (hashed(token),)).fetchone()
    return row and row["subject"]


# -- shared screens ----------------------------------------------------------

class TooMany(Exception):
    pass


def pair_screen(conn) -> tuple[str, str]:
    """A screen asks to join: the token it keeps, and the code it shows."""
    conn.execute("DELETE FROM screen WHERE NOT approved AND created_at < now() - interval '10 minutes'")
    if conn.execute("SELECT count(*) AS n FROM screen WHERE NOT approved").fetchone()["n"] >= 10:
        raise TooMany
    token, code = secrets.token_urlsafe(32), f"{secrets.randbelow(10**6):06d}"
    conn.execute("DELETE FROM screen WHERE NOT approved AND code = %s", (code,))
    conn.execute("INSERT INTO screen (token_hash, code) VALUES (%s, %s)", (hashed(token), code))
    return token, code


def screen_of(conn, token: str | None) -> dict | None:
    if not token:
        return None
    return conn.execute("SELECT id, approved, code, last_seen FROM screen WHERE token_hash = %s AND (approved OR"
                        " created_at > now() - interval '10 minutes')", (hashed(token),)).fetchone()
