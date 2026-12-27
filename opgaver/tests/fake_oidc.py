"""A stand-in for Authentik: signs in whoever the page asks for. Tests only."""

import base64
import hashlib
import json
import secrets
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

ISSUER = sys.argv[1]
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
JWK = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key())) | {"kid": "k", "alg": "RS256", "use": "sig"}
codes: dict = {}


class Handler(BaseHTTPRequestHandler):
    def answer(self, body, status=200, kind="application/json", **headers):
        self.send_response(status)
        self.send_header("content-type", kind)
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())

    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path.endswith("openid-configuration"):
            self.answer({"issuer": ISSUER, "authorization_endpoint": ISSUER + "authorize",
                         "token_endpoint": ISSUER + "token", "jwks_uri": ISSUER + "jwks"})
        elif url.path.endswith("jwks"):
            self.answer({"keys": [JWK]})
        elif "sub" in q:
            code = secrets.token_urlsafe(8)
            codes[code] = q
            self.answer(b"", 302, location=q["redirect_uri"] + "?" + urlencode({"code": code, "state": q["state"]}))
        else:
            links = "".join(f'<p><a href="{self.path}&sub={s}">{s}</a>' for s in ("sub-1", "sub-2", "sub-3"))
            self.answer(links.encode(), kind="text/html")

    def do_POST(self):
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers["content-length"])).decode()).items()}
        q = codes.pop(form.get("code"), None)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=")
        login = base64.b64decode(self.headers["authorization"].split()[1])
        if not q or q["code_challenge"].encode() != challenge or login != b"opgaver:test-secret":
            return self.answer({"error": "invalid_grant"}, 400)
        now = int(time.time())
        claims = {"iss": ISSUER, "aud": "opgaver", "sub": q["sub"], "iat": now, "exp": now + 300, "nonce": q["nonce"]}
        claims |= {k: q[k] for k in ("name", "preferred_username") if k in q}
        self.answer({"id_token": jwt.encode(claims, KEY, "RS256", {"kid": "k"}), "access_token": "x"})

    def log_message(self, *a):
        pass


ThreadingHTTPServer(("0.0.0.0", 9000), Handler).serve_forever()
