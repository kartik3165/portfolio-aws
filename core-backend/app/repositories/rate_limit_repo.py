import time

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from app.core.config import settings


class RateLimitStore:
    """Per-IP request counters backed by DynamoDB using fixed time windows.

    Each (IP, rule, window) combination maps to one item whose sort key encodes
    the current window, so an expired window never blocks a fresh one.
    """

    def __init__(self, dynamo_resource=None) -> None:
        self._dynamo = dynamo_resource or self._make_dynamo()
        self._table = self._dynamo.Table(settings.RATE_LIMIT_TABLE)
        self._enabled = True

    @staticmethod
    def _make_dynamo():
        kwargs = {"region_name": settings.AWS_REGION}
        if settings.DYNAMODB_ENDPOINT:
            kwargs["endpoint_url"] = settings.DYNAMODB_ENDPOINT
        return boto3.resource("dynamodb", **kwargs)

    @property
    def enabled(self) -> bool:
        return self._enabled

    async def increment(self, ip: str, rule_id: str, window_seconds: int) -> int:
        """Atomically increment the counter for the current window.

        Returns the new count. Creates the item on first hit in the window.
        """
        now = int(time.time())
        window_start = now // window_seconds * window_seconds
        pk = f"RATE#{ip}"
        sk = f"{rule_id}#{window_start}"
        expires_at = window_start + window_seconds

        try:
            resp = self._table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="ADD requests :inc SET expires_at = :exp",
                ExpressionAttributeValues={":inc": 1, ":exp": expires_at},
                ReturnValues="ALL_NEW",
            )
            return int(resp["Attributes"]["requests"])
        except ClientError:
            # Item doesn't exist yet — create it
            self._table.put_item(
                Item={
                    "PK": pk,
                    "SK": sk,
                    "requests": 1,
                    "expires_at": expires_at,
                }
            )
            return 1

    async def cleanup_expired(self) -> int:
        """Remove expired rate limit entries. Call from cron job."""
        now = int(time.time())
        removed = 0
        try:
            resp = self._table.scan()
            items = resp.get("Items", [])
            for item in items:
                if int(item.get("expires_at", 0)) < now:
                    self._table.delete_item(
                        Key={"PK": item["PK"], "SK": item["SK"]}
                    )
                    removed += 1
        except ClientError:
            pass
        return removed
