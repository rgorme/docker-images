"""Sign-in through OpenID Connect (Authentik), the same way as Opgaver.

Whoever Authentik lets in is one of the household, and nothing here depends on
which of them. The session is the app's own. When it ends, Authentik signs the
person in again without asking, as long as they are still allowed.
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

SESSION_DAYS = 30
PREFIX = "__Host-" if config.SECURE else ""
SESSION, LOGIN = PREFIX + "hjemmet", PREFIX + "hjemmet-login"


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


def finish(cookie: str | None, state: str | None, code: str | None) -> None:
    """Returns only when the provider vouches for whoever came back."""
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


# -- sessions ----------------------------------------------------------------

def open_session(conn) -> str:
    conn.execute("DELETE FROM session WHERE expires_at < now()")
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO session VALUES (%s, %s)",
                 (hashed(token), datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)))
    return token


def close_session(conn, token: str | None) -> None:
    if token:
        conn.execute("DELETE FROM session WHERE token_hash = %s", (hashed(token),))


def signed_in(conn, token: str | None) -> bool:
    return bool(token) and conn.execute("SELECT 1 FROM session WHERE token_hash = %s AND expires_at > now()",
                                        (hashed(token),)).fetchone() is not None
