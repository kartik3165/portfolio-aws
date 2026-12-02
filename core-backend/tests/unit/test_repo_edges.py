"""Edge branches not reachable through the HTTP flow: DynamoDB error handling,
malformed stored data, the dynamo factory, and the D1 REST client used by the
migration scripts."""
import asyncio
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import httpx
import pytest
from botocore.exceptions import ClientError

from app.db.database import D1RestClient
from app.repositories.auth_repo import LOCKOUT_MINUTES, AuthRepo

ERR = ClientError({"Error": {"Code": "Throttled"}}, "Op")


_UNSET = object()


def repo_with(table, creds=_UNSET):
    dynamo = MagicMock()
    dynamo.Table.return_value = table
    repo = AuthRepo(session=MagicMock(), dynamo_resource=dynamo)
    if creds is not _UNSET:
        async def get_credentials():
            return creds
        repo.get_credentials = get_credentials
    return repo


def run(coro):
    return asyncio.run(coro)


# --- lockout state reads/writes fail open on DynamoDB errors ---

def test_lockout_reads_fail_open():
    table = MagicMock()
    table.get_item.side_effect = ERR
    table.delete_item.side_effect = ERR
    repo = repo_with(table)
    assert run(repo.is_locked_out("ip")) is False
    assert run(repo.retry_after_seconds("ip")) == LOCKOUT_MINUTES * 60
    run(repo.clear_failed_attempts("ip"))  # swallowed


@pytest.mark.parametrize("item,expected", [
    (None, LOCKOUT_MINUTES * 60),
    ({"fail_count": 2}, 0),
    # naive time on purpose: the repo stores naive timestamps
    ({"locked_until": (datetime.now() - timedelta(minutes=1)).isoformat()}, 0),  # noqa: DTZ005
])
def test_retry_after_seconds(item, expected):
    table = MagicMock()
    table.get_item.return_value = {"Item": item} if item else {}
    assert run(repo_with(table).retry_after_seconds("ip")) == expected


def test_is_locked_out_without_locked_until():
    table = MagicMock()
    table.get_item.return_value = {"Item": {"fail_count": 2}}
    assert run(repo_with(table).is_locked_out("ip")) is False


def test_record_failed_attempt_propagates_errors():
    table = MagicMock()
    table.update_item.side_effect = ERR
    with pytest.raises(ClientError):
        run(repo_with(table).record_failed_attempt("ip"))


# --- TOTP / backup code edge input ---

def test_totp_step_empty_input():
    assert AuthRepo.totp_step("", "123456") is None
    assert AuthRepo.totp_step("JBSWY3DPEHPK3PXP", "") is None


@pytest.mark.parametrize("creds", [None, {"backup_codes": ""}, {"backup_codes": "not a list ["}])
def test_consume_backup_code_rejects_missing_or_malformed(creds):
    assert run(repo_with(MagicMock(), creds=creds).consume_backup_code("ABCDEFGH")) is False


# --- dynamo factory ---

def test_get_dynamo_uses_endpoint(monkeypatch):
    monkeypatch.undo()  # drop the autouse fake so the real factory runs
    from app.api import deps
    from app.core.config import settings

    monkeypatch.setattr(settings, "DYNAMODB_ENDPOINT", "http://localhost:8000")
    with patch("boto3.resource") as resource:
        deps.get_dynamo()
    resource.assert_called_once_with(
        "dynamodb", region_name=settings.AWS_REGION, endpoint_url="http://localhost:8000"
    )


# --- D1 REST client ---

def d1_with(handler):
    transport = httpx.MockTransport(handler)
    real = httpx.AsyncClient
    return patch("httpx.AsyncClient", lambda **kw: real(transport=transport, **kw))


def test_d1_query_sends_params_and_parses_rows():
    seen = {}

    def handler(request):
        seen["body"] = request.read()
        seen["auth"] = request.headers["Authorization"]
        return httpx.Response(200, json={"success": True, "result": [{"results": [{"a": 1}]}]})

    with d1_with(handler):
        rows = run(D1RestClient("acc", "db", "tok").query("SELECT ?", [1]))
    assert rows == [{"a": 1}]
    assert seen["auth"] == "Bearer tok" and b'"params":["1"]' in seen["body"]


def test_d1_query_without_results_key():
    with d1_with(lambda r: httpx.Response(200, json={"success": True, "result": {}})):
        assert run(D1RestClient("a", "d", "t").query("SELECT 1")) == []


def test_d1_batch_flattens_rows():
    body = {"success": True, "result": [{"results": [{"a": 1}]}, {"meta": {}}, {"results": [{"a": 2}]}]}
    with d1_with(lambda r: httpx.Response(200, json=body)):
        assert run(D1RestClient("a", "d", "t").batch([{"sql": "x"}])) == [{"a": 1}, {"a": 2}]


@pytest.mark.parametrize("method", ["query", "batch"])
def test_d1_failure_raises(method):
    with d1_with(lambda r: httpx.Response(200, json={"success": False})), pytest.raises(RuntimeError, match="D1"):
        arg = "SELECT 1" if method == "query" else []
        run(getattr(D1RestClient("a", "d", "t"), method)(arg))


def test_d1_retries_on_429_then_succeeds():
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"success": True, "result": []})

    with d1_with(handler), patch("asyncio.sleep", return_value=None):
        assert run(D1RestClient("a", "d", "t").query("x")) == []
    assert len(calls) == 2


def test_d1_gives_up_after_repeated_429():
    with d1_with(lambda r: httpx.Response(429)), patch("asyncio.sleep", return_value=None), pytest.raises(RuntimeError, match="Max retries"):
        run(D1RestClient("a", "d", "t").query("x"))


def test_d1_network_errors_retry_then_raise():
    def handler(request):
        raise httpx.ConnectError("down")

    with d1_with(handler), patch("asyncio.sleep", return_value=None), pytest.raises(httpx.ConnectError):
        run(D1RestClient("a", "d", "t").query("x"))
