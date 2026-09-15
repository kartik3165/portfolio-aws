"""DynamoDB resource for high-contention tables (rate_limits, login_attempts)."""

import boto3
from app.core.config import settings


def get_dynamo_resource():
    """Create a DynamoDB resource using settings from config."""
    kwargs = {"region_name": settings.AWS_REGION}
    if settings.DYNAMODB_ENDPOINT:
        kwargs["endpoint_url"] = settings.DYNAMODB_ENDPOINT
    return boto3.resource("dynamodb", **kwargs)
