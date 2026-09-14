#!/usr/bin/env python3
"""
Migrate data from local DynamoDB to local SQLite.

Usage:
    python scripts/migrate_dynamo_to_sql.py [--dry-run]
"""

import argparse
import json
import os
import sys
from datetime import datetime

import boto3
from sqlalchemy import create_engine, text

# Add project root to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./portfolio.db")


def parse_args():
    parser = argparse.ArgumentParser(description="Migrate DynamoDB to SQLite")
    parser.add_argument("--dry-run", action="store_true", help="Print counts without writing")
    return parser.parse_args()


def get_dynamodb_resource():
    endpoint = os.getenv("DYNAMODB_ENDPOINT", "http://localhost:8001")
    return boto3.resource("dynamodb", endpoint_url=endpoint, region_name="ap-south-1")


def scan_table(dynamo, table_name: str) -> list:
    """Scan all items from a DynamoDB table."""
    table = dynamo.Table(table_name)
    items = []
    paginator = table.meta.client.get_paginator("scan")
    for page in paginator.paginate(TableName=table_name):
        items.extend(page.get("Items", []))
    return items


def migrate_blogs(dynamo, engine, dry_run: bool):
    """Migrate BlogsTable → blogs."""
    items = scan_table(dynamo, "BlogsTable")
    print(f"BlogsTable: {len(items)} items")
    if dry_run or not items:
        return

    with engine.connect() as conn:
        for item in items:
            conn.execute(
                text("""
                    INSERT OR REPLACE INTO blogs
                    (id, slug, title, excerpt, author, date, readtime, image, gallery, tags, content, is_draft, created_at, updated_at)
                    VALUES (:id, :slug, :title, :excerpt, :author, :date, :readtime, :image, :gallery, :tags, :content, :is_draft, :created_at, :updated_at)
                """),
                {
                    "id": item["id"],
                    "slug": item["slug"],
                    "title": item["title"],
                    "excerpt": item["excerpt"],
                    "author": item["author"],
                    "date": item["date"],
                    "readtime": item["readtime"],
                    "image": item.get("image"),
                    "gallery": json.dumps(item.get("gallery", [])),
                    "tags": json.dumps(item.get("tags", [])),
                    "content": item["content"],
                    "is_draft": 1 if item.get("is_draft") else 0,
                    "created_at": item["created_at"],
                    "updated_at": item["updated_at"],
                },
            )
        conn.commit()
    print(f"  → Inserted {len(items)} blogs")


def migrate_projects(dynamo, engine, dry_run: bool):
    """Migrate ProjectsTable → projects."""
    items = scan_table(dynamo, "ProjectsTable")
    print(f"ProjectsTable: {len(items)} items")
    if dry_run or not items:
        return

    with engine.connect() as conn:
        for item in items:
            # Map DynamoDB fields to SQL columns
            title = item.get("name", item.get("title", ""))
            excerpt = item.get("shortDesc", item.get("excerpt", ""))
            content = item.get("fullDesc", item.get("content", ""))
            image = item.get("coverImage", item.get("image"))

            # Convert tech list to simple string list for tags
            tech = item.get("tech", [])
            if tech and isinstance(tech[0], dict):
                tags = [t.get("name", str(t)) for t in tech]
            else:
                tags = tech

            # Store screenshots as gallery
            gallery = item.get("screenshots", item.get("gallery", []))

            conn.execute(
                text("""
                    INSERT OR REPLACE INTO projects
                    (id, slug, title, excerpt, content, image, gallery, tags, is_draft, created_at, updated_at)
                    VALUES (:id, :slug, :title, :excerpt, :content, :image, :gallery, :tags, :is_draft, :created_at, :updated_at)
                """),
                {
                    "id": item["id"],
                    "slug": item["slug"],
                    "title": title,
                    "excerpt": excerpt,
                    "content": content,
                    "image": image,
                    "gallery": json.dumps(gallery),
                    "tags": json.dumps(tags),
                    "is_draft": 1 if item.get("is_draft") else 0,
                    "created_at": item["created_at"],
                    "updated_at": item["updated_at"],
                },
            )
        conn.commit()
    print(f"  → Inserted {len(items)} projects")


def migrate_auth(dynamo, engine, dry_run: bool):
    """Migrate ProfileTable (ADMIN#CREDENTIALS) → admin_credentials."""
    items = scan_table(dynamo, "ProfileTable")
    print(f"ProfileTable: {len(items)} items")
    if dry_run:
        return

    for item in items:
        if item.get("PK") == "ADMIN#CREDENTIALS":
            # Convert backup_codes to JSON string
            backup_codes = item.get("backup_codes", [])
            if backup_codes and isinstance(backup_codes[0], dict):
                backup_codes_str = json.dumps(backup_codes)
            else:
                backup_codes_str = json.dumps(backup_codes)

            with engine.connect() as conn:
                conn.execute(
                    text("""
                        INSERT OR REPLACE INTO admin_credentials
                        (id, email, password_hash, totp_secret, totp_secret_enc, backup_codes, token_version, last_refresh_jti, created_at, updated_at)
                        VALUES (1, :email, :password_hash, :totp_secret, :totp_secret_enc, :backup_codes, :token_version, :last_refresh_jti, :created_at, :updated_at)
                    """),
                    {
                        "email": item.get("email", ""),
                        "password_hash": item.get("password_hash", ""),
                        "totp_secret": item.get("totp_secret", ""),
                        "totp_secret_enc": 1 if item.get("totp_secret_enc") else 0,
                        "backup_codes": backup_codes_str,
                        "token_version": int(item.get("token_version", "0")),
                        "last_refresh_jti": item.get("last_refresh_jti"),
                        "created_at": item.get("created_at", datetime.now().isoformat()),
                        "updated_at": item.get("updated_at", datetime.now().isoformat()),
                    },
                )
                conn.commit()
            print(f"  → Migrated admin credentials for {item.get('email')}")


def migrate_skills(dynamo, engine, dry_run: bool):
    """Migrate SkillsTable → skills."""
    items = scan_table(dynamo, "SkillsTable")
    print(f"SkillsTable: {len(items)} items")
    if dry_run or not items:
        return

    # SkillsTable stores individual skill items with SK=SKILL#<name>
    skills = []
    for item in items:
        sk = item.get("SK", "")
        if sk.startswith("SKILL#"):
            skill_name = sk[7:]  # Remove "SKILL#" prefix
            skills.append(skill_name)

    if skills:
        with engine.connect() as conn:
            conn.execute(
                text("""
                    INSERT OR REPLACE INTO skills (id, data, updated_by, updated_at)
                    VALUES (1, :data, :updated_by, :updated_at)
                """),
                {
                    "data": json.dumps(skills),
                    "updated_by": "migration",
                    "updated_at": datetime.now().isoformat(),
                },
            )
            conn.commit()
        print(f"  → Migrated {len(skills)} skills")
    else:
        print("  → No skills found")


def migrate_comments(dynamo, engine, dry_run: bool):
    """Migrate BlogCommentsTable → comments."""
    items = scan_table(dynamo, "BlogCommentsTable")
    print(f"BlogCommentsTable: {len(items)} items")
    if dry_run or not items:
        return

    with engine.connect() as conn:
        for item in items:
            # BlogCommentsTable uses PK=BLOG#<blogId> and SK=COMMENT#<commentId>
            blog_id = item.get("blog_id", "")
            if not blog_id and item.get("PK", "").startswith("BLOG#"):
                blog_id = item["PK"][5:]  # Remove "BLOG#" prefix

            conn.execute(
                text("""
                    INSERT OR REPLACE INTO comments
                    (id, blog_id, name, body, date, created_at)
                    VALUES (:id, :blog_id, :name, :body, :date, :created_at)
                """),
                {
                    "id": item.get("id", item.get("comment_id", "")),
                    "blog_id": blog_id,
                    "name": item.get("name", ""),
                    "body": item.get("body", item.get("comment", "")),
                    "date": item.get("date", ""),
                    "created_at": item.get("created_at", datetime.now().isoformat()),
                },
            )
        conn.commit()
    print(f"  → Inserted {len(items)} comments")


def main():
    args = parse_args()
    dynamodb = get_dynamodb_resource()

    # Use synchronous engine for migration
    sync_url = DATABASE_URL.replace("+aiosqlite", "")
    engine = create_engine(sync_url)

    print("=== DynamoDB → SQLite Migration ===\n")

    migrate_blogs(dynamodb, engine, args.dry_run)
    migrate_projects(dynamodb, engine, args.dry_run)
    migrate_auth(dynamodb, engine, args.dry_run)
    migrate_skills(dynamodb, engine, args.dry_run)
    migrate_comments(dynamodb, engine, args.dry_run)

    print("\n=== Migration complete ===")


if __name__ == "__main__":
    main()
