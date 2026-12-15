"""OpenID Connect client for organization single sign-on (authorization code flow with PKCE).

Works with any standards-compliant provider: Microsoft Entra ID, Okta, Google Workspace,
Auth0, Ping, Keycloak, OneLogin. Discovery documents and signing keys are cached.
"""

import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx
import jwt

from app.core.config import get_settings

_DISCOVERY_TTL_S = 3600
_cache: dict[str, tuple[float, dict]] = {}
_ALLOWED_ALGS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"]


class OidcError(Exception):
    pass


# Seams for tests: a fake identity provider replaces these two.
def _http_get_json(url: str) -> dict:
    r = httpx.get(url, timeout=10, follow_redirects=False)
    r.raise_for_status()
    return r.json()


def _http_post_form(url: str, data: dict, auth: tuple[str, str]) -> dict:
    r = httpx.post(url, data=data, auth=auth, timeout=10, headers={"Accept": "application/json"})
    if r.status_code >= 400:
        raise OidcError(f"identity provider rejected the sign-in ({r.status_code}): {r.text[:300]}")
    return r.json()


def _cached(url: str) -> dict:
    hit = _cache.get(url)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    try:
        doc = _http_get_json(url)
    except (httpx.HTTPError, ValueError) as e:
        raise OidcError(f"could not reach the identity provider at {url}: {e}") from None
    _cache[url] = (time.monotonic() + _DISCOVERY_TTL_S, doc)
    return doc


def clear_cache() -> None:
    _cache.clear()


def discovery(issuer: str) -> dict:
    doc = _cached(issuer.rstrip("/") + "/.well-known/openid-configuration")
    for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not doc.get(key):
            raise OidcError(f"identity provider discovery document has no {key}")
    return doc


def redirect_uri() -> str:
    return get_settings().public_api_url.rstrip("/") + "/api/v1/auth/sso/callback"


@dataclass
class AuthRequest:
    url: str
    state: str
    nonce: str
    code_verifier: str


def authorization_request(issuer: str, client_id: str, login_hint: str | None = None) -> AuthRequest:
    doc = discovery(issuer)
    state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    params = {"response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri(),
              "scope": "openid email profile", "state": state, "nonce": nonce,
              "code_challenge": challenge, "code_challenge_method": "S256"}
    if login_hint:
        params["login_hint"] = login_hint
    sep = "&" if "?" in doc["authorization_endpoint"] else "?"
    return AuthRequest(doc["authorization_endpoint"] + sep + urlencode(params), state, nonce, verifier)


def exchange_code(issuer: str, client_id: str, client_secret: str, code: str, code_verifier: str, nonce: str) -> dict:
    """Swap the authorization code for tokens and return the verified ID token claims."""
    doc = discovery(issuer)
    try:
        tokens = _http_post_form(doc["token_endpoint"], {
            "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri(),
            "code_verifier": code_verifier, "client_id": client_id,
        }, (client_id, client_secret))
    except httpx.HTTPError as e:
        raise OidcError(f"could not reach the identity provider: {e}") from None
    id_token = tokens.get("id_token")
    if not id_token:
        raise OidcError("identity provider returned no ID token")
    return verify_id_token(doc, issuer, client_id, id_token, nonce)


def verify_id_token(doc: dict, issuer: str, client_id: str, id_token: str, nonce: str) -> dict:
    try:
        header = jwt.get_unverified_header(id_token)
    except jwt.PyJWTError as e:
        raise OidcError(f"malformed ID token: {e}") from None
    if header.get("alg") not in _ALLOWED_ALGS:
        raise OidcError(f"ID token uses an unsupported algorithm: {header.get('alg')}")
    key = _signing_key(doc["jwks_uri"], header.get("kid"))
    try:
        claims = jwt.decode(id_token, key=key, algorithms=_ALLOWED_ALGS, audience=client_id,
                            issuer=doc.get("issuer") or issuer, leeway=60,
                            options={"require": ["exp", "iat", "sub", "aud", "iss"]})
    except jwt.PyJWTError as e:
        raise OidcError(f"ID token failed verification: {e}") from None
    if not nonce or not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise OidcError("ID token nonce does not match this sign-in")
    return claims


def _signing_key(jwks_uri: str, kid: str | None):
    for attempt in range(2):
        jwks = _cached(jwks_uri)
        try:
            keyset = jwt.PyJWKSet.from_dict(jwks)
        except jwt.PyJWTError as e:
            raise OidcError(f"identity provider published unusable signing keys: {e}") from None
        for k in keyset.keys:
            if kid is None or k.key_id == kid:
                return k.key
        _cache.pop(jwks_uri, None)  # keys may have rotated: refetch once
    raise OidcError("ID token was signed with a key the identity provider does not publish")


def email_from_claims(claims: dict) -> str | None:
    if claims.get("email_verified") is False:
        return None
    # Microsoft Entra ID often omits `email`; `preferred_username`/`upn` carry the sign-in address.
    for key in ("email", "preferred_username", "upn"):
        v = claims.get(key)
        if isinstance(v, str) and "@" in v:
            return v.strip().lower()
    return None


def role_from_claims(claims: dict, mapping: dict, default: str) -> str:
    """Map IdP group/role claims to a SkillOS role. Highest privilege wins."""
    claim = mapping.get("claim") if mapping else None
    if not claim:
        return default
    raw = claims.get(claim)
    values = {str(v) for v in raw} if isinstance(raw, list) else ({str(raw)} if raw is not None else set())
    for role in ("admin", "expert", "learner"):
        if values & {str(v) for v in mapping.get(role, [])}:
            return role
    return default


def describe(claims: dict) -> str:
    """A short, safe summary of claims for audit records."""
    return json.dumps({k: claims.get(k) for k in ("iss", "sub", "email", "preferred_username") if k in claims})
