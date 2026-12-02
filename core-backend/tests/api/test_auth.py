"""Admin auth: bootstrap, password + TOTP login, backup codes, refresh rotation,
logout, TOTP rotation, lockout. SQLite for credentials, fake DynamoDB for
login attempts / TOTP replay state."""
import pytest
from pyotp import TOTP

from app.core.config import settings
from app.core.security import create_preauth_token

EMAIL = "admin@example.com"
PASSWORD = "ChangeMeStrongPassword123!"
BOOTSTRAP = {"x-bootstrap-secret": "bootstrap-secret"}


@pytest.fixture
def init(client):
    r = client.post("/admin/auth/init", headers=BOOTSTRAP)
    assert r.status_code == 200, r.text
    return r.json()


def preauth(client):
    r = client.post("/admin/login", json={"email": EMAIL, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()["preauth_token"]


def totp_login(client, code):
    return client.post("/admin/login/totp", json={"preauth_token": preauth(client), "totp_code": code})


@pytest.fixture
def logged_in(client, init):
    r = totp_login(client, TOTP(init["totp_secret"]).now())
    assert r.status_code == 200, r.text
    return client


def wrong_code(secret):
    return next(c for c in ("000000", "111111", "222222", "333333")
                if not TOTP(secret).verify(c, valid_window=1))


# --- bootstrap ---

class TestInit:
    def test_requires_header(self, client):
        assert client.post("/admin/auth/init").status_code == 422

    def test_wrong_secret(self, client):
        assert client.post("/admin/auth/init", headers={"x-bootstrap-secret": "x"}).status_code == 401

    def test_unconfigured_secret(self, client, monkeypatch):
        monkeypatch.setattr(settings, "BOOTSTRAP_SECRET", "")
        assert client.post("/admin/auth/init", headers=BOOTSTRAP).status_code == 500

    def test_missing_admin_env(self, client, monkeypatch):
        monkeypatch.setattr(settings, "ADMIN_PASSWORD", "")
        assert client.post("/admin/auth/init", headers=BOOTSTRAP).status_code == 500

    def test_success_once(self, client, init):
        assert init["email"] == EMAIL and init["totp_secret"] and len(init["backup_codes"]) == 10
        assert client.post("/admin/auth/init", headers=BOOTSTRAP).status_code == 409

    def test_works_without_encryption_key(self, client, monkeypatch):
        monkeypatch.setattr(settings, "TOTP_ENCRYPTION_KEY", "")
        secret = client.post("/admin/auth/init", headers=BOOTSTRAP).json()["totp_secret"]
        assert totp_login(client, TOTP(secret).now()).status_code == 200


# --- login ---

class TestLogin:
    def test_before_init(self, client):
        r = client.post("/admin/login", json={"email": EMAIL, "password": PASSWORD})
        assert r.status_code == 401

    def test_wrong_email_and_password(self, client, init):
        assert client.post("/admin/login", json={"email": "x@example.com", "password": PASSWORD}).status_code == 401
        assert client.post("/admin/login", json={"email": EMAIL, "password": "WrongPass123"}).status_code == 401

    def test_preauth_has_no_session(self, client, init):
        preauth(client)
        assert client.get("/admin/auth").status_code == 401

    def test_full_login(self, logged_in):
        assert logged_in.get("/admin/auth").json() == {"email": EMAIL, "valid": True}

    def test_wrong_totp(self, client, init):
        assert totp_login(client, wrong_code(init["totp_secret"])).status_code == 401

    def test_totp_code_replay_rejected(self, client, init):
        code = TOTP(init["totp_secret"]).now()
        assert totp_login(client, code).status_code == 200
        assert totp_login(client, code).status_code == 401

    def test_invalid_preauth(self, client, init):
        r = client.post("/admin/login/totp", json={"preauth_token": "bad", "totp_code": "123456"})
        assert r.status_code == 401

    def test_preauth_for_other_email(self, client, init):
        token = create_preauth_token({"sub": "other@example.com"})
        r = client.post("/admin/login/totp", json={"preauth_token": token, "totp_code": "123456"})
        assert r.status_code == 401

    @pytest.mark.asyncio
    async def test_totp_not_configured(self, client, init, db_session):
        from sqlalchemy import text

        await db_session.execute(text("UPDATE admin_credentials SET totp_secret = ''"))
        await db_session.commit()
        r = client.post("/admin/login/totp", json={"preauth_token": preauth(client), "totp_code": "123456"})
        assert r.status_code == 500


# --- backup codes ---

class TestBackupCodes:
    def test_single_use(self, client, init):
        code = init["backup_codes"][0]
        assert totp_login(client, code).status_code == 200
        assert totp_login(client, code).status_code == 401

    def test_unknown_code(self, client, init):
        assert totp_login(client, "ZZZZZZZZ").status_code == 401

    def test_regenerate(self, logged_in, init):
        assert logged_in.post("/admin/backup-codes").status_code == 200
        new = logged_in.post("/admin/backup-codes").json()["backup_codes"]
        assert len(new) == 10
        assert totp_login(logged_in, init["backup_codes"][1]).status_code == 401
        assert totp_login(logged_in, new[0]).status_code == 200

    def test_regenerate_requires_auth(self, client):
        assert client.post("/admin/backup-codes").status_code == 401


# --- lockout ---

def test_lockout_after_repeated_failures(client, init):
    for _ in range(5):
        client.post("/admin/login", json={"email": EMAIL, "password": "WrongPass123"})
    r = client.post("/admin/login", json={"email": EMAIL, "password": PASSWORD})
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0


def test_lockout_is_per_ip(client, init, fake_dynamo):
    from app.repositories.auth_repo import AuthRepo

    table = fake_dynamo.Table(settings.LOGIN_ATTEMPTS_TABLE)
    repo = AuthRepo(session=None, dynamo_resource=fake_dynamo)
    import anyio
    for _ in range(5):
        anyio.run(repo.record_failed_attempt, "203.0.113.1")
    assert anyio.run(repo.is_locked_out, "203.0.113.1")
    assert not anyio.run(repo.is_locked_out, "testclient")
    assert client.post("/admin/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    assert sum("LOGIN_ATTEMPTS" in str(k) for k in table.items) == 1


def test_success_clears_failures(client, init, fake_dynamo):
    client.post("/admin/login", json={"email": EMAIL, "password": "WrongPass123"})
    assert totp_login(client, TOTP(init["totp_secret"]).now()).status_code == 200
    items = fake_dynamo.Table(settings.LOGIN_ATTEMPTS_TABLE).items
    assert not any("LOGIN_ATTEMPTS" in str(k) for k in items)


def test_rate_limit_on_login(client, init):
    codes = [client.post("/admin/login", json={"email": "x@example.com", "password": "WrongPass123"}).status_code
             for _ in range(11)]
    assert codes[-1] == 429 and 429 not in codes[:10]


# --- sessions ---

class TestSession:
    def test_auth_requires_cookie(self, client):
        assert client.get("/admin/auth").status_code == 401

    def test_refresh_after_login_not_flagged_as_reuse(self, logged_in, init, client):
        # a second login must not make its first refresh look like a replay
        assert logged_in.post("/admin/refresh").status_code == 200
        totp_login(logged_in, init["backup_codes"][0])
        assert logged_in.post("/admin/refresh").status_code == 200

    def test_refresh_rotates_and_detects_reuse(self, logged_in):
        old = logged_in.cookies.get("refresh_token")
        assert logged_in.post("/admin/refresh").status_code == 200
        assert logged_in.cookies.get("refresh_token") != old
        logged_in.cookies.set("refresh_token", old)
        r = logged_in.post("/admin/refresh")
        assert r.status_code == 401 and "reuse" in r.json()["detail"]

    def test_refresh_requires_cookie(self, client):
        assert client.post("/admin/refresh").status_code == 401

    def test_logout_revokes_refresh(self, logged_in):
        token = logged_in.cookies.get("refresh_token")
        assert logged_in.post("/admin/logout").status_code == 200
        logged_in.cookies.set("refresh_token", token)
        assert logged_in.post("/admin/refresh").json()["detail"] == "Refresh token revoked"

    def test_logout_with_bad_token(self, client):
        client.cookies.set("refresh_token", "garbage")
        assert client.post("/admin/logout").status_code == 200

    def test_refresh_for_unknown_admin(self, client, init):
        from app.core.security import create_refresh_token
        client.cookies.set("refresh_token", create_refresh_token({"sub": "x@example.com", "ver": 0}))
        assert client.post("/admin/refresh").status_code == 401

    def test_refresh_token_without_sub(self, client):
        from app.core.security import create_refresh_token
        client.cookies.set("refresh_token", create_refresh_token({"ver": 0}))
        assert client.post("/admin/refresh").status_code == 401


# --- endpoints needing initialized creds ---

@pytest.mark.parametrize("method,path,body", [
    ("get", "/admin/auth", None),
    ("post", "/admin/auth/totp/rotate", {"totp_code": "123456"}),
    ("post", "/admin/auth/totp/confirm", {"totp_code": "123456"}),
    ("post", "/admin/backup-codes", None),
])
def test_endpoints_before_init(auth_client, method, path, body):
    kwargs = {"json": body} if body else {}
    assert getattr(auth_client, method)(path, **kwargs).status_code == 404


# --- TOTP rotation ---

class TestTOTPRotate:
    def test_rotate_and_confirm(self, logged_in, init):
        old = init["totp_secret"]
        assert logged_in.post("/admin/auth/totp/confirm", json={"totp_code": "123456"}).status_code == 400
        assert logged_in.post("/admin/auth/totp/rotate", json={"totp_code": wrong_code(old)}).status_code == 401

        r = logged_in.post("/admin/auth/totp/rotate", json={"totp_code": TOTP(old).now()})
        assert r.status_code == 200 and r.json()["otpauth_uri"].startswith("otpauth://")
        new = r.json()["totp_secret"]

        bad = logged_in.post("/admin/auth/totp/confirm", json={"totp_code": wrong_code(new)})
        assert bad.status_code == 401
        ok = logged_in.post("/admin/auth/totp/confirm", json={"totp_code": TOTP(new).now()})
        assert ok.status_code == 200
        assert logged_in.post("/admin/auth/totp/confirm", json={"totp_code": "123456"}).status_code == 400
