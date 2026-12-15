"""Enterprise features: sign-in sessions, lockout, user admin, audit log, SCIM, SSO, operations."""

import base64
import csv
import hashlib
import io
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import Settings, get_settings, production_problems
from app.identity import oidc
from app.seed.demo import DEMO_PASSWORD

API = "/api/v1"
H = lambda tok: {"Authorization": f"Bearer {tok}"}  # noqa: E731


def _login_tokens(client, email="learner@demo.skillos.dev", password=DEMO_PASSWORD):
    r = client.post(f"{API}/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


def _user_id(client, email, admin):
    users = client.get(f"{API}/users", params={"q": email, "include_inactive": True}, headers=admin).json()["items"]
    return next(u["id"] for u in users if u["email"] == email)


# ---------- sessions and tokens ----------

def test_refresh_rotates_and_reuse_revokes_session(client, demo):
    tok = _login_tokens(client)
    r1 = client.post(f"{API}/auth/refresh", json={"refresh_token": tok["refresh_token"]})
    assert r1.status_code == 200
    new = r1.json()
    assert new["refresh_token"] != tok["refresh_token"]
    # The old refresh token was already exchanged: presenting it again looks like theft.
    r2 = client.post(f"{API}/auth/refresh", json={"refresh_token": tok["refresh_token"]})
    assert r2.status_code == 401 and "already used" in r2.json()["detail"]
    # ...and the whole session, including the newest tokens, is now dead.
    assert client.get(f"{API}/auth/me", headers=H(new["access_token"])).status_code == 401
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": new["refresh_token"]}).status_code == 401


def test_logout_ends_only_this_device(client, demo):
    a, b = _login_tokens(client), _login_tokens(client)
    sessions = client.get(f"{API}/auth/sessions", headers=H(a["access_token"])).json()
    assert len(sessions) == 2 and sum(s["current"] for s in sessions) == 1
    assert client.post(f"{API}/auth/logout", headers=H(a["access_token"])).status_code == 204
    assert client.get(f"{API}/auth/me", headers=H(a["access_token"])).status_code == 401
    assert client.get(f"{API}/auth/me", headers=H(b["access_token"])).status_code == 200
    assert client.post(f"{API}/auth/logout-all", headers=H(b["access_token"])).status_code == 204
    assert client.get(f"{API}/auth/me", headers=H(b["access_token"])).status_code == 401


def test_deactivation_takes_effect_immediately(client, demo, admin):
    tok = _login_tokens(client)
    uid = _user_id(client, "learner@demo.skillos.dev", admin)
    assert client.patch(f"{API}/users/{uid}", json={"is_active": False}, headers=admin).status_code == 200
    assert client.get(f"{API}/auth/me", headers=H(tok["access_token"])).status_code == 401
    assert client.post(f"{API}/auth/login", json={"email": "learner@demo.skillos.dev",
                                                 "password": DEMO_PASSWORD}).status_code == 401
    # Inactive users are hidden by default, visible to admins on request.
    emails = [u["email"] for u in client.get(f"{API}/users", headers=admin).json()["items"]]
    assert "learner@demo.skillos.dev" not in emails
    assert client.patch(f"{API}/users/{uid}", json={"is_active": True}, headers=admin).status_code == 200
    _login_tokens(client)


def test_role_change_forces_new_sign_in_and_last_admin_is_kept(client, demo, admin):
    tok = _login_tokens(client)
    uid = _user_id(client, "learner@demo.skillos.dev", admin)
    r = client.patch(f"{API}/users/{uid}", json={"role": "expert"}, headers=admin)
    assert r.status_code == 200 and r.json()["role"] == "expert"
    assert client.get(f"{API}/auth/me", headers=H(tok["access_token"])).status_code == 401
    me = client.get(f"{API}/auth/me", headers=admin).json()
    r = client.patch(f"{API}/users/{me['id']}", json={"role": "learner"}, headers=admin)
    assert r.status_code == 400 and "at least one active admin" in r.json()["detail"]


def test_lockout_after_repeated_failures_and_admin_unlock(client, demo, admin):
    for _ in range(5):
        r = client.post(f"{API}/auth/login", json={"email": "learner2@demo.skillos.dev", "password": "wrong-pass"})
        assert r.status_code == 401
    # Locked: even the right password is refused for now.
    r = client.post(f"{API}/auth/login", json={"email": "learner2@demo.skillos.dev", "password": DEMO_PASSWORD})
    assert r.status_code == 423
    uid = _user_id(client, "learner2@demo.skillos.dev", admin)
    assert client.post(f"{API}/users/{uid}/unlock", headers=admin).status_code == 204
    _login_tokens(client, "learner2@demo.skillos.dev")
    actions = [e["action"] for e in client.get(f"{API}/audit-logs", headers=admin).json()["items"]]
    assert "auth.locked" in actions and "user.unlocked" in actions


def test_password_policy_and_change(client, demo):
    tok = _login_tokens(client)
    h = H(tok["access_token"])
    r = client.post(f"{API}/auth/password", json={"current_password": DEMO_PASSWORD, "new_password": "short"},
                    headers=h)
    assert r.status_code == 422
    other = _login_tokens(client)
    r = client.post(f"{API}/auth/password", json={"current_password": DEMO_PASSWORD,
                                                  "new_password": "a brand new passphrase"}, headers=h)
    assert r.status_code == 204
    assert client.get(f"{API}/auth/me", headers=h).status_code == 200  # this device stays signed in
    assert client.get(f"{API}/auth/me", headers=H(other["access_token"])).status_code == 401
    _login_tokens(client, password="a brand new passphrase")


def test_self_registration_can_be_disabled(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "allow_self_registration", False)
    r = client.post(f"{API}/auth/register", json={"email": "x@corp.co", "password": "a-long-password",
                                                  "full_name": "X", "organization_name": "Corp"})
    assert r.status_code == 403
    assert client.get(f"{API}/system/public-config").json()["self_registration"] is False


# ---------- audit log ----------

def test_audit_log_is_org_scoped_filterable_and_exportable(client, demo, admin):
    client.post(f"{API}/users", json={"email": "new@x.co", "full_name": "New", "password": "long-enough-pw",
                                     "role": "learner"}, headers={**admin, "X-Request-ID": "trace-abc-123"})
    page = client.get(f"{API}/audit-logs", params={"action": "user.created"}, headers=admin).json()
    assert page["total"] == 1
    entry = page["items"][0]
    assert entry["actor_email"] == "admin@demo.skillos.dev" and entry["request_id"] == "trace-abc-123"
    assert client.get(f"{API}/audit-logs", params={"action": "auth."}, headers=admin).json()["total"] >= 1

    r = client.get(f"{API}/audit-logs/export", headers=admin)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert any(row["action"] == "user.created" for row in rows)
    r = client.get(f"{API}/audit-logs/export", params={"format": "jsonl"}, headers=admin)
    assert r.status_code == 200 and r.text.count("\n") >= 2

    # Another organization sees none of it; non-admins can't read it at all.
    reg = client.post(f"{API}/auth/register", json={"email": "boss@other.co", "password": "a-long-password",
                                                    "full_name": "Boss", "organization_name": "Other"}).json()
    other = client.get(f"{API}/audit-logs", headers=H(reg["access_token"])).json()
    assert all(e["action"] == "org.created" for e in other["items"])
    learner = H(_login_tokens(client)["access_token"])
    assert client.get(f"{API}/audit-logs", headers=learner).status_code == 403


# ---------- SCIM ----------

@pytest.fixture
def scim(client, admin):
    r = client.post(f"{API}/org/scim-tokens", json={"name": "Okta"}, headers=admin)
    assert r.status_code == 201
    return {"Authorization": f"Bearer {r.json()['token']}", "Content-Type": "application/scim+json"}


def test_scim_user_lifecycle(client, demo, admin, scim):
    body = {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"], "userName": "Jane.Doe@acme.com",
            "externalId": "00u1", "name": {"givenName": "Jane", "familyName": "Doe"}, "active": True,
            "roles": [{"value": "expert"}]}
    r = client.post("/scim/v2/Users", json=body, headers=scim)
    assert r.status_code == 201, r.text
    u = r.json()
    assert u["userName"] == "jane.doe@acme.com" and u["roles"][0]["value"] == "expert"
    assert r.headers["content-type"].startswith("application/scim+json")
    assert client.post("/scim/v2/Users", json=body, headers=scim).status_code == 409

    found = client.get("/scim/v2/Users", params={"filter": 'userName eq "jane.doe@acme.com"'}, headers=scim).json()
    assert found["totalResults"] == 1 and found["Resources"][0]["id"] == u["id"]
    assert client.get("/scim/v2/Users", params={"filter": 'externalId eq "00u1"'}, headers=scim).json()[
        "totalResults"] == 1
    assert client.get("/scim/v2/Users", params={"filter": 'title co "x"'}, headers=scim).status_code == 400

    # Entra ID style patch: capitalised op, string boolean.
    r = client.patch(f"/scim/v2/Users/{u['id']}", headers=scim, json={
        "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
        "Operations": [{"op": "Replace", "path": "displayName", "value": "Jane Q. Doe"},
                       {"op": "Replace", "path": "active", "value": "False"}]})
    assert r.status_code == 200 and r.json()["active"] is False and r.json()["displayName"] == "Jane Q. Doe"
    # Okta style patch: no path, object value.
    r = client.patch(f"/scim/v2/Users/{u['id']}", headers=scim, json={
        "Operations": [{"op": "replace", "value": {"active": True}}]})
    assert r.json()["active"] is True

    r = client.put(f"/scim/v2/Users/{u['id']}", headers=scim, json={**body, "displayName": "Jane Doe",
                                                                      "roles": [{"value": "admin"}]})
    assert r.status_code == 200 and r.json()["roles"][0]["value"] == "admin"

    assert client.delete(f"/scim/v2/Users/{u['id']}", headers=scim).status_code == 204
    assert client.get(f"/scim/v2/Users/{u['id']}", headers=scim).json()["active"] is False
    actions = [e["action"] for e in client.get(f"{API}/audit-logs", params={"target_id": u["id"]},
                                               headers=admin).json()["items"]]
    assert {"user.created", "user.updated", "user.deactivated"} <= set(actions)


def test_scim_deprovisioning_signs_user_out(client, demo, admin, scim):
    tok = _login_tokens(client)
    uid = _user_id(client, "learner@demo.skillos.dev", admin)
    r = client.patch(f"/scim/v2/Users/{uid}", headers=scim,
                     json={"Operations": [{"op": "replace", "path": "active", "value": False}]})
    assert r.status_code == 200
    assert client.get(f"{API}/auth/me", headers=H(tok["access_token"])).status_code == 401


def test_scim_auth_and_isolation(client, demo, admin, scim):
    assert client.get("/scim/v2/Users", headers={"Authorization": "Bearer nope"}).status_code == 401
    reg = client.post(f"{API}/auth/register", json={"email": "boss@other.co", "password": "a-long-password",
                                                    "full_name": "Boss", "organization_name": "Other"}).json()
    other_id = client.get(f"{API}/auth/me", headers=H(reg["access_token"])).json()["id"]
    r = client.get(f"/scim/v2/Users/{other_id}", headers=scim)
    assert r.status_code == 404 and r.json()["schemas"] == ["urn:ietf:params:scim:api:messages:2.0:Error"]
    assert all(u["userName"].endswith("@demo.skillos.dev")
               for u in client.get("/scim/v2/Users", headers=scim).json()["Resources"])

    tokens = client.get(f"{API}/org/scim-tokens", headers=admin).json()
    assert client.delete(f"{API}/org/scim-tokens/{tokens[0]['id']}", headers=admin).status_code == 204
    assert client.get("/scim/v2/Users", headers=scim).status_code == 401


# ---------- SSO (OIDC) against a fake identity provider ----------

ISSUER = "https://idp.example.com"


class FakeIdP:
    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        self.jwks = {"keys": [{**jwk, "kid": "k1", "use": "sig", "alg": "RS256"}]}
        self.claims: dict = {}
        self.pending: dict = {}  # nonce/challenge from the authorization request
        self.nonce_override: str | None = None

    def get_json(self, url):
        if url == f"{ISSUER}/.well-known/openid-configuration":
            return {"issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/authorize",
                    "token_endpoint": f"{ISSUER}/token", "jwks_uri": f"{ISSUER}/jwks"}
        if url == f"{ISSUER}/jwks":
            return self.jwks
        raise ValueError(f"unknown host for {url}")  # what an unreachable issuer looks like to oidc

    def post_form(self, url, data, auth):
        assert url == f"{ISSUER}/token" and auth == ("skillos-client", "s3cret")
        challenge = base64.urlsafe_b64encode(hashlib.sha256(data["code_verifier"].encode()).digest()).rstrip(b"=")
        if challenge.decode() != self.pending["code_challenge"]:
            raise oidc.OidcError("PKCE verification failed")
        now = int(time.time())
        claims = {"iss": ISSUER, "aud": "skillos-client", "iat": now, "exp": now + 300,
                  "nonce": self.nonce_override or self.pending["nonce"], **self.claims}
        return {"id_token": jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": "k1"})}


@pytest.fixture
def idp(monkeypatch):
    fake = FakeIdP()
    oidc.clear_cache()
    monkeypatch.setattr(oidc, "_http_get_json", fake.get_json)
    monkeypatch.setattr(oidc, "_http_post_form", fake.post_form)
    yield fake
    oidc.clear_cache()


def _configure_sso(client, admin, **over):
    body = {"issuer": ISSUER, "client_id": "skillos-client", "client_secret": "s3cret",
            "allowed_domains": ["acme.com"], "default_role": "learner",
            "role_mapping": {"claim": "groups", "expert": ["Instructors"]}, **over}
    r = client.put(f"{API}/org/sso", json=body, headers=admin)
    assert r.status_code == 200, r.text
    return r.json()


def _sso_sign_in(client, idp, claims):
    idp.claims = claims
    r = client.get(f"{API}/auth/sso/demo-tvet/start", params={"next": "/app/skills"},
                   follow_redirects=False)
    assert r.status_code == 302, r.text
    q = {k: v[0] for k, v in parse_qs(urlparse(r.headers["location"]).query).items()}
    if "sso_error" in q:
        return None, q["sso_error"]
    assert q["code_challenge_method"] == "S256" and q["redirect_uri"].endswith("/api/v1/auth/sso/callback")
    idp.pending = q
    r = client.get(f"{API}/auth/sso/callback", params={"code": "abc", "state": q["state"]}, follow_redirects=False)
    loc = urlparse(r.headers["location"])
    if loc.path == "/login":
        return None, parse_qs(loc.query)["sso_error"][0]
    assert loc.path == "/sso/callback"
    frag = {k: v[0] for k, v in parse_qs(loc.fragment).items()}
    assert frag["next"] == "/app/skills"
    tok = client.post(f"{API}/auth/sso/exchange", json={"code": frag["code"]})
    assert tok.status_code == 200
    # Single use.
    assert client.post(f"{API}/auth/sso/exchange", json={"code": frag["code"]}).status_code == 401
    return tok.json(), None


def _org_slug(client, admin):
    return client.get(f"{API}/org/sso", headers=admin).json()


def test_sso_provisions_user_with_mapped_role(client, demo, admin, idp):
    cfg = _configure_sso(client, admin)
    assert cfg["has_client_secret"] and "client_secret" not in cfg
    tok, err = _sso_sign_in(client, idp, {"sub": "idp-42", "email": "pat@acme.com", "email_verified": True,
                                          "name": "Pat Example", "groups": ["Everyone", "Instructors"]})
    assert err is None
    me = client.get(f"{API}/auth/me", headers=H(tok["access_token"])).json()
    assert me["email"] == "pat@acme.com" and me["role"] == "expert" and me["source"] == "sso"

    # Second sign-in finds the same account; losing the group demotes them.
    tok, _ = _sso_sign_in(client, idp, {"sub": "idp-42", "email": "pat@acme.com", "groups": []})
    assert client.get(f"{API}/auth/me", headers=H(tok["access_token"])).json()["role"] == "learner"
    sso_users = [u for u in client.get(f"{API}/users", params={"q": "pat@"}, headers=admin).json()["items"]]
    assert len(sso_users) == 1


def test_sso_refusals(client, demo, admin, idp):
    _configure_sso(client, admin)
    _, err = _sso_sign_in(client, idp, {"sub": "x1", "email": "eve@evil.com"})
    assert err and "domain" in err
    _, err = _sso_sign_in(client, idp, {"sub": "x2", "email": "pat@acme.com", "email_verified": False})
    assert err and "verified email" in err
    idp.nonce_override = "replayed-nonce"
    _, err = _sso_sign_in(client, idp, {"sub": "x3", "email": "pat@acme.com"})
    assert err and "single sign-on failed" in err
    idp.nonce_override = None
    _configure_sso(client, admin, auto_provision=False, client_secret=None)
    _, err = _sso_sign_in(client, idp, {"sub": "x4", "email": "newbie@acme.com"})
    assert err and "don't have a SkillOS account" in err
    reasons = {e["details"].get("reason") for e in client.get(f"{API}/audit-logs", params={"action": "sso."},
                                                              headers=admin).json()["items"]}
    assert {"domain_not_allowed", "no_email", "not_provisioned"} <= reasons


def test_sso_callback_rejects_state_mismatch(client, demo, admin, idp):
    _configure_sso(client, admin)
    client.get(f"{API}/auth/sso/demo-tvet/start", follow_redirects=False)
    r = client.get(f"{API}/auth/sso/callback", params={"code": "abc", "state": "forged"}, follow_redirects=False)
    assert urlparse(r.headers["location"]).path == "/login"


def test_enforced_sso_blocks_password_sign_in_except_admins(client, demo, admin, idp):
    _configure_sso(client, admin, enforce_sso=True)
    r = client.post(f"{API}/auth/login", json={"email": "learner@demo.skillos.dev", "password": DEMO_PASSWORD})
    assert r.status_code == 403 and "single sign-on" in r.json()["detail"]
    _login_tokens(client, "admin@demo.skillos.dev")  # break-glass
    d = client.get(f"{API}/auth/sso/discover", params={"email": "someone@acme.com"}).json()
    assert d["enforce_sso"] and d["login_url"].endswith("/demo-tvet/start")


def test_sso_config_validates_issuer(client, demo, admin, idp):
    r = client.put(f"{API}/org/sso", json={"issuer": "https://wrong.example.com", "client_id": "c",
                                           "client_secret": "s"}, headers=admin)
    assert r.status_code == 422 and "could not use that issuer" in r.json()["detail"]
    r = client.put(f"{API}/org/sso", json={"issuer": ISSUER, "client_id": "c", "client_secret": "s",
                                           "enforce_sso": True}, headers=admin)
    assert r.status_code == 422


# ---------- operations ----------

def test_probes_metrics_and_headers(client):
    assert client.get("/health").json()["status"] == "ok"
    r = client.get("/ready")
    assert r.status_code == 200 and r.json()["checks"]["database"] == "ok"
    r = client.get("/health", headers={"X-Request-ID": "lb-check-1"})
    assert r.headers["x-request-id"] == "lb-check-1"
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert len(client.get("/health", headers={"X-Request-ID": "bad id with spaces"}).headers["x-request-id"]) == 32
    m = client.get("/metrics").text
    assert 'skillos_http_requests_total{method="GET",route="/health",status="200"}' in m


def test_production_config_refuses_unsafe_defaults():
    from app.core.config import DEV_JWT_SECRET

    problems = production_problems(Settings(env="production", jwt_secret=DEV_JWT_SECRET, seed_demo_data=True,
                                            database_url="sqlite:///x.db", auto_create_schema=True,
                                            public_web_url="http://localhost:5173"))
    assert len(problems) == 5
    ok = Settings(env="production", jwt_secret="x" * 48, database_url="postgresql+psycopg://u:p@db/s",
                  seed_demo_data=False, auto_create_schema=False, public_web_url="https://skillos.acme.com")
    assert production_problems(ok) == []


def test_migrations_match_models(tmp_path: Path):
    from alembic import command
    from alembic.autogenerate import compare_metadata
    from alembic.config import Config
    from alembic.migration import MigrationContext
    from sqlalchemy import create_engine

    from app.core.db import Base

    root = Path(__file__).resolve().parents[1]
    eng = create_engine(f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    with eng.begin() as conn:
        cfg.attributes["connection"] = conn
        cfg.attributes["configure_logger"] = False
        command.upgrade(cfg, "head")
    with eng.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == [], f"models and migrations differ; run `alembic revision --autogenerate`: {diff}"
