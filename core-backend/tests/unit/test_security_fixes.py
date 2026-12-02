"""Regression tests for the security-audit fixes (CSRF origin check, per-IP
lockout, TOTP replay, refresh-jti on login, comments on unknown blogs)."""
import asyncio
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError
from pyotp import TOTP, random_base32

from app.main import ALLOWED_ORIGINS
from app.repositories.auth_repo import AuthRepo


class CondTable:
    """In-memory DynamoDB table supporting the conditional SET used by claim_totp_step."""

    def __init__(self):
        self.items = {}

    def update_item(self, Key, UpdateExpression, ExpressionAttributeValues,
                    ConditionExpression=None, **_):
        item = self.items.setdefault(Key["PK"], {})
        step = ExpressionAttributeValues[":s"]
        if "last_step" in item and not item["last_step"] < step:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "UpdateItem")
        item["last_step"] = step


def make_repo(table):
    dynamo = MagicMock()
    dynamo.Table.return_value = table
    return AuthRepo(session=MagicMock(), dynamo_resource=dynamo)


# --- CSRF: Origin check on unsafe /admin requests ---

def test_foreign_origin_rejected_on_admin_post(client):
    r = client.post("/admin/backup-codes", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_null_origin_rejected(client):
    r = client.post("/admin/logout", headers={"Origin": "null"})
    assert r.status_code == 403


def test_allowed_origin_passes(client):
    r = client.post("/admin/logout", headers={"Origin": ALLOWED_ORIGINS[0]})
    assert r.status_code == 200


def test_no_origin_passes(client):
    assert client.post("/admin/logout").status_code == 200


def test_placeholder_origins_not_allowed():
    assert "https://example.pages.dev" not in ALLOWED_ORIGINS


# --- TOTP replay ---

def test_totp_code_cannot_be_reused():
    repo = make_repo(CondTable())
    secret = random_base32()
    step = repo.totp_step(secret, TOTP(secret).now())
    assert step is not None
    assert asyncio.run(repo.claim_totp_step(step)) is True
    assert asyncio.run(repo.claim_totp_step(step)) is False
    assert asyncio.run(repo.claim_totp_step(step - 1)) is False
    assert asyncio.run(repo.claim_totp_step(step + 1)) is True


def test_claim_totp_step_propagates_other_errors():
    table = MagicMock()
    table.update_item.side_effect = ClientError({"Error": {"Code": "Throttled"}}, "UpdateItem")
    with pytest.raises(ClientError):
        asyncio.run(make_repo(table).claim_totp_step(1))


def test_totp_step_rejects_wrong_code():
    secret = random_base32()
    assert AuthRepo.totp_step(secret, "000000" if TOTP(secret).now() != "000000" else "111111") is None


# --- Per-IP lockout ---

def test_lockout_keyed_by_ip():
    table = MagicMock()
    table.update_item.return_value = {"Attributes": {"fail_count": 5}}
    repo = make_repo(table)
    asyncio.run(repo.record_failed_attempt("198.51.100.1"))
    keys = {c.kwargs["Key"]["PK"] for c in table.update_item.call_args_list}
    assert keys == {"LOGIN_ATTEMPTS#198.51.100.1"}


# --- Comments only on published blogs ---

def test_comment_on_unknown_blog_404(client):
    r = client.post("/public/comment/does-not-exist", json={"name": "a", "body": "b"})
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_comment_stored_under_canonical_id(client, db_session):
    from app.db.models import Blog

    db_session.add(Blog(
        id="b1", slug="hello", title="t", excerpt="e", author="a", date="d",
        readtime="1", content="c", is_draft=0, created_at="x", updated_at="x",
    ))
    await db_session.commit()
    r = client.post("/public/comment/hello", json={"name": "a", "body": "b"})
    assert r.status_code == 200
    assert client.get("/public/comment/b1").json()[0]["body"] == "b"
