"""Sign in with Google, using the standard OpenID Connect code flow with PKCE."""

import base64
import hashlib
import hmac
import json
import re
import secrets
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx
import jwt

from .access import Identity
from .bounded import fetch
from .errors import ApiError, invalid

GOOGLE = "https://accounts.google.com"
_MAX_REPLY_BYTES = 1024 * 1024  # A discovery document, key set or token is a few KB.
# One path on this site. A second slash or any backslash could name another site.
_LOCAL_PATH = re.compile(r"/(?![/\\])[^\\\x00-\x20\x7f]{0,500}")


@dataclass(frozen=True)
class SignInSettings:
    client_id: str
    client_secret: str = field(repr=False)
    public_url: str
    issuer: str = GOOGLE

    @property
    def callback(self) -> str:
        return f"{self.public_url}/auth/callback"


def is_loopback(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1")


def local_path(wanted: str) -> str:
    """Where to go after signing in: always on this site."""
    return wanted if _LOCAL_PATH.fullmatch(wanted) else "/"


def _unavailable() -> ApiError:
    return ApiError(503, "SIGN_IN_UNAVAILABLE", "Google sign-in is not answering. Try again soon.")


def _refused() -> ApiError:
    return ApiError(401, "SIGN_IN_FAILED", "Google sign-in could not be confirmed.")


class SignIn:
    def __init__(self, client: httpx.AsyncClient, settings: SignInSettings) -> None:
        self._client = client
        self._settings = settings

    async def start(self, return_to: str) -> tuple[str, str]:
        """The provider page to visit, and a cookie that ties the reply to this browser."""
        endpoints = await self._discover()
        ticket = {
            "state": secrets.token_urlsafe(32),
            "nonce": secrets.token_urlsafe(32),
            "verifier": secrets.token_urlsafe(48),
            "return_to": local_path(return_to),
        }
        challenge = hashlib.sha256(ticket["verifier"].encode()).digest()
        query = {
            "response_type": "code",
            "client_id": self._settings.client_id,
            "redirect_uri": self._settings.callback,
            "scope": "openid email",
            "state": ticket["state"],
            "nonce": ticket["nonce"],
            "code_challenge": base64.urlsafe_b64encode(challenge).rstrip(b"=").decode(),
            "code_challenge_method": "S256",
        }
        cookie = base64.urlsafe_b64encode(json.dumps(ticket).encode()).decode()
        return f"{endpoints['authorization_endpoint']}?{urlencode(query)}", cookie

    async def finish(self, cookie: str, state: str, code: str) -> tuple[Identity, str]:
        try:
            ticket = json.loads(base64.urlsafe_b64decode(cookie))
            expected, nonce = str(ticket["state"]), str(ticket["nonce"])
            verifier, return_to = str(ticket["verifier"]), str(ticket["return_to"])
            same = hmac.compare_digest(expected.encode(), state.encode())
        except (ValueError, KeyError, TypeError, RecursionError) as exc:
            raise invalid("This sign-in has expired. Start again.") from exc
        if not same:
            raise invalid("This sign-in was started in another browser. Start again.")
        endpoints = await self._discover()
        reply = await self._ask(
            "POST",
            endpoints["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self._settings.callback,
                "client_id": self._settings.client_id,
                "client_secret": self._settings.client_secret,
                "code_verifier": verifier,
            },
        )
        keys = await self._ask("GET", endpoints["jwks_uri"])
        return self._verify(str(reply.get("id_token", "")), keys, nonce), local_path(return_to)

    def _verify(self, token: str, keys: dict[str, Any], nonce: str) -> Identity:
        ours = self._settings
        try:
            wanted = jwt.get_unverified_header(token).get("kid")
            key = next(k for k in jwt.PyJWKSet.from_dict(keys).keys if k.key_id == wanted)
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=ours.client_id,
                # Google may leave the scheme off its own name.
                issuer=[ours.issuer, ours.issuer.removeprefix("https://")],
                leeway=60,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
        except (jwt.PyJWTError, StopIteration) as exc:
            raise _refused() from exc
        if not hmac.compare_digest(str(claims.get("nonce", "")).encode(), nonce.encode()):
            raise _refused()
        if claims.get("azp", ours.client_id) != ours.client_id:
            raise _refused()
        email = str(claims.get("email", "")).strip().lower()
        if claims.get("email_verified") is not True or "@" not in email:
            raise ApiError(403, "EMAIL_NOT_VERIFIED", "Google has not verified your address.")
        # Google vouches for current control only of Gmail and Google Workspace addresses.
        owns = email.endswith("@gmail.com") or bool(claims.get("hd"))
        return Identity(ours.issuer, str(claims["sub"]), email, owns)

    async def _discover(self) -> dict[str, str]:
        issuer = self._settings.issuer
        found = await self._ask("GET", f"{issuer}/.well-known/openid-configuration")
        names = ("authorization_endpoint", "token_endpoint", "jwks_uri")
        endpoints = {name: str(found.get(name, "")) for name in names}
        for url in endpoints.values():
            if not url.startswith("https://") and not (is_loopback(issuer) and is_loopback(url)):
                raise _unavailable()
        if found.get("issuer") != issuer:
            raise _unavailable()
        return endpoints

    async def _ask(
        self, method: str, url: str, data: dict[str, str] | None = None
    ) -> dict[str, Any]:
        try:
            reply, content = await fetch(
                self._client, method, url, _MAX_REPLY_BYTES, data=data, timeout=10
            )
            body = json.loads(content or b"")
        except (httpx.HTTPError, ValueError) as exc:
            raise _unavailable() from exc
        if reply.status_code >= 500 or not isinstance(body, dict):
            raise _unavailable()
        if reply.status_code != 200:  # a used or forged code
            raise _refused()
        return body
