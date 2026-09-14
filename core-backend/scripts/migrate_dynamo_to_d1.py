#!/usr/bin/env python3
"""
Migrate data from DynamoDB to Cloudflare D1 (SQLite).

Usage:
    python scripts/migrate_dynamo_to_d1.py --source local --target local --dry-run
    python scripts/migrate_dynamo_to_d1.py --source prod --target remote
"""

import argparse
import asyncio
import json
import os
import sys

import boto3
from botocore.exceptions import ClientError

# Add project root to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core.config import settings
from app.db.database import D1RestClient


def parse_args():
    parser = argparse.ArgumentParser(description="Migrate DynamoDB to D1")
    parser.add_argument("--source", choices=["local", "prod"], required=True, help="Source DynamoDB environment")
    parser.add_argument("--target", choices=["local", "remote"], required=True, help="Target D1 environment")
    parser.add_argument("--dry-run", action="store_true", help="Print counts without writing")
    return parser.parse_args()


def get_dynamodb_resource(source: str):
    if source == "local":
        endpoint = os.getenv("DYNAMODB_ENDPOINT", "http://localhost:8001")
        return boto3.resource("dynamodb", endpoint_url=endpoint, region_name="ap-south-1")
    else:
        return boto3.resource("dynamodb", region_name="ap-south-1")


def get_d1_client(target: str):
    if target == "local":
        # For local, we use SQLAlchemy directly
        return None
    else:
        return D1RestClient(
            account_id=settings.CLOUDFLARE_ACCOUNT_ID,
            database_id=settings.CLOUDFLARE_DATABASE_ID,
            token=settings.CLOUDFLARE_D1_TOKEN,
        )


async def migrate_table(dynamo_table, table_name: str, d1_client, dry_run: bool):
    """Migrate a single DynamoDB table to D1."""
    print(f"\n--- Migrating {table_name} ---")
    
    # Scan all items
    items = []
    paginator = dynamo_table.meta.client.get_paginator("scan")
    for page in paginator.paginate(TableName=table_name):
        items.extend(page.get("Items", []))
    
    print(f"Found {len(items)} items in {table_name}")
    
    if dry_run:
        return
    
    # Transform and batch insert
    await insert_to_d1(table_name, items, d1_client)


async def insert_to_d1(table_name: str, items: list, d1_client):
    """Transform DynamoDB items and insert into D1."""
    if not items:
        return
    
    # For now, just print the first item as example
    print(f"Sample item from {table_name}: {json.dumps(items[0], default=str)[:500]}")
    print(f"Would insert {len(items)} items to D1 table {table_name}")


async def main():
    args = parse_args()
    
    # Load environment
    if args.source == "prod":
        # Ensure we have AWS credentials
        pass
    
    dynamodb = get_dynamodb_resource(args.source)
    d1_client = get_d1_client(args.target)
    
    tables = [
        "BlogsTable",
        "BlogCommentsTable",
        "SkillsTable",
        "ProjectsTable",
        "ProfileTable",
        "RateLimitsTable",
    ]
    
    for table_name in tables:
        try:
            table = dynamodb.Table(table_name)
            await migrate_table(table, table_name, d1_client, args.dry_run)
        except ClientError as e:
            if e.response["Error"]["Code"] == "ResourceNotFoundException": # type: ignore
                print(f"Table {table_name} not found, skipping")
            else:
                raise
    
    print("\n=== Migration complete ===")


if __name__ == "__main__":
    asyncio.run(main())