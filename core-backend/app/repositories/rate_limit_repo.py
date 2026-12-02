import time

import boto3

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

        Returns the new count.
        """
        now = int(time.time())
        window_start = now // window_seconds * window_seconds
        pk = f"RATE#{ip}"
        sk = f"{rule_id}#{window_start}"
        expires_at = window_start + window_seconds

        # ADD creates the item on first hit; errors propagate (the middleware
        # fails open) instead of silently resetting the counter.
        resp = self._table.update_item(
            Key={"PK": pk, "SK": sk},
            UpdateExpression="ADD requests :inc SET expires_at = :exp",
            ExpressionAttributeValues={":inc": 1, ":exp": expires_at},
            ReturnValues="ALL_NEW",
        )
        return int(resp["Attributes"]["requests"])
