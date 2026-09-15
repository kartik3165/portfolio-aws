#!/usr/bin/env python3
"""
Migrate production DynamoDB → Cloudflare D1.
One SQL file per row to avoid D1 multi-statement issues.

Usage:
    python scripts/migrate_prod_dynamo_to_d1.py [--dry-run] [--table blogs]
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime

import boto3

DATABASE_ID = os.getenv("CLOUDFLARE_DATABASE_ID", "861aeb35-10dc-4be4-b26d-481943d5bea1")


def parse_args():
    parser = argparse.ArgumentParser(description="Migrate production DynamoDB → D1")
    parser.add_argument("--dry-run", action="store_true", help="Print SQL without executing")
    parser.add_argument("--table", type=str, help="Migrate only this table (blogs,projects,skills,admin,comments)")
    return parser.parse_args()


def get_dynamodb_resource():
    return boto3.resource("dynamodb", region_name="ap-south-1")


def scan_table(dynamo, table_name: str) -> list:
    table = dynamo.Table(table_name)
    items = []
    paginator = table.meta.client.get_paginator("scan")
    for page in paginator.paginate(TableName=table_name):
        items.extend(page.get("Items", []))
    return items


def run_sql(sql: str, label: str = "") -> bool:
    with tempfile.NamedTemporaryFile(mode="w", suffix=".sql", delete=False) as f:
        f.write(sql + "\n")
        tmp = f.name
    try:
        result = subprocess.run(
            ["npx", "wrangler", "d1", "execute", "portfolio-db", "--remote", "--file", tmp],
            capture_output=True, text=True, timeout=60,
        )
        if result.returncode != 0:
            for line in result.stderr.split("\n"):
                if "ERROR" in line:
                    print(f"  ✗ {label}: {line.strip()[:150]}")
                    return False
            return False
        return True
    finally:
        os.unlink(tmp)


def esc(val) -> str:
    if val is None:
        return ""
    return str(val).replace("\\", "\\\\").replace("'", "''").replace("\n", "\\n").replace("\r", "")


def migrate_blogs(dynamo, dry_run: bool):
    items = scan_table(dynamo, "BlogsTable")
    print(f"\n[Blogs] DynamoDB: {len(items)} items")
    ok = 0
    for item in items:
        sql = (
            f"INSERT OR REPLACE INTO blogs "
            f"(id, slug, title, excerpt, author, date, readtime, image, gallery, tags, content, is_draft, created_at, updated_at) "
            f"VALUES ('{esc(item['id'])}', '{esc(item['slug'])}', '{esc(item['title'])}', "
            f"'{esc(item['excerpt'])}', '{esc(item['author'])}', '{esc(item['date'])}', "
            f"'{esc(item['readtime'])}', '{esc(item.get('image', ''))}', "
            f"'{esc(json.dumps(item.get('gallery', [])))}', '{esc(json.dumps(item.get('tags', [])))}', "
            f"'{esc(item['content'])}', "
            f"{1 if item.get('is_draft') else 0}, '{esc(item['created_at'])}', '{esc(item['updated_at'])}')"
        )
        if dry_run:
            print(f"  [dry-run] {item['title'][:60]}")
            ok += 1
        else:
            if run_sql(sql, item["title"][:30]):
                ok += 1
                print(f"  ✓ {item['title'][:60]}")
    print(f"  → {ok}/{len(items)} blogs")


def migrate_projects(dynamo, dry_run: bool):
    items = scan_table(dynamo, "ProjectsTable")
    print(f"\n[Projects] DynamoDB: {len(items)} items")
    ok = 0
    for item in items:
        title = esc(item.get("name", item.get("title", "")))
        excerpt = esc(item.get("shortDesc", item.get("excerpt", "")))
        content = esc(item.get("fullDesc", item.get("content", "")))
        image = esc(item.get("coverImage", item.get("image", "")))
        tech = item.get("tech", [])
        if tech and isinstance(tech[0], dict):
            tags = json.dumps([t.get("name", str(t)) for t in tech])
        else:
            tags = json.dumps(tech)
        gallery = json.dumps(item.get("screenshots", item.get("gallery", [])))
        is_draft = 1 if item.get("is_draft") else 0

        sql = (
            f"INSERT OR REPLACE INTO projects "
            f"(id, slug, title, excerpt, content, image, gallery, tags, is_draft, created_at, updated_at) "
            f"VALUES ('{esc(item['id'])}', '{esc(item['slug'])}', '{title}', '{excerpt}', "
            f"'{content}', '{image}', '{esc(gallery)}', '{esc(tags)}', "
            f"{is_draft}, '{esc(item['created_at'])}', '{esc(item['updated_at'])}')"
        )
        if dry_run:
            print(f"  [dry-run] {title[:60]}")
            ok += 1
        else:
            if run_sql(sql, title[:30]):
                ok += 1
                print(f"  ✓ {title[:60]}")
    print(f"  → {ok}/{len(items)} projects")


def migrate_admin(dynamo, dry_run: bool):
    items = scan_table(dynamo, "ProfileTable")
    print(f"\n[Admin] DynamoDB: {len(items)} items")
    for item in items:
        if item.get("PK") == "ADMIN#CREDENTIALS":
            backup_codes = json.dumps(item.get("backup_codes", []))
            is_enc = 1 if item.get("totp_secret_enc") else 0
            token_version = int(item.get("token_version", "0"))
            created = esc(item.get("created_at", datetime.now().isoformat()))
            updated = esc(item.get("updated_at", datetime.now().isoformat()))
            last_jti = esc(item.get("last_refresh_jti", ""))

            sql = (
                f"INSERT OR REPLACE INTO admin_credentials "
                f"(id, email, password_hash, totp_secret, totp_secret_enc, backup_codes, "
                f"token_version, last_refresh_jti, created_at, updated_at) "
                f"VALUES (1, '{esc(item.get('email', ''))}', '{esc(item.get('password_hash', ''))}', "
                f"'{esc(item.get('totp_secret', ''))}', {is_enc}, '{esc(backup_codes)}', "
                f"{token_version}, '{last_jti}', '{created}', '{updated}')"
            )
            if dry_run:
                print(f"  [dry-run] {item.get('email')}")
            else:
                if run_sql(sql, "admin"):
                    print(f"  ✓ {item.get('email')}")


def migrate_skills(dynamo, dry_run: bool):
    items = scan_table(dynamo, "SkillsTable")
    print(f"\n[Skills] DynamoDB: {len(items)} items")
    skills = []
    for item in items:
        sk = item.get("SK", "")
        if sk.startswith("SKILL#"):
            skills.append(sk[7:])
    if not skills:
        print("  → no skills")
        return
    now = datetime.now().isoformat()
    sql = (
        f"INSERT OR REPLACE INTO skills (id, data, updated_by, updated_at) "
        f"VALUES (1, '{esc(json.dumps(skills))}', 'migration', '{now}')"
    )
    if dry_run:
        print(f"  [dry-run] {len(skills)} skills")
    else:
        if run_sql(sql, "skills"):
            print(f"  ✓ {len(skills)} skills")


def migrate_comments(dynamo, dry_run: bool):
    items = scan_table(dynamo, "BlogCommentsTable")
    print(f"\n[Comments] DynamoDB: {len(items)} items")

    # Get valid blog IDs for FK check
    blog_items = scan_table(dynamo, "BlogsTable")
    valid_blog_ids = {item["id"] for item in blog_items}

    ok = 0
    skipped = 0
    for item in items:
        blog_id = item.get("blog_id", "")
        if not blog_id and item.get("PK", "").startswith("BLOG#"):
            blog_id = item["PK"][5:]
        comment_id = esc(item.get("id", item.get("comment_id", "")))

        if blog_id not in valid_blog_ids:
            print(f"  ⚠ skipped orphaned comment (blog_id={blog_id[:8]}... not in BlogsTable)")
            skipped += 1
            continue

        sql = (
            f"INSERT OR REPLACE INTO comments (id, blog_id, name, body, date, created_at) "
            f"VALUES ('{comment_id}', '{esc(blog_id)}', '{esc(item.get('name', ''))}', "
            f"'{esc(item.get('body', item.get('comment', '')))}', "
            f"'{esc(item.get('date', ''))}', '{esc(item.get('created_at', datetime.now().isoformat()))}')"
        )
        if dry_run:
            print(f"  [dry-run] comment on {blog_id[:8]}")
            ok += 1
        else:
            if run_sql(sql, f"comment-{blog_id[:8]}"):
                ok += 1
                print(f"  ✓ comment on {blog_id[:8]}")
    print(f"  → {ok}/{len(items)} comments ({skipped} orphaned skipped)")


def main():
    args = parse_args()
    dynamodb = get_dynamodb_resource()
    print("=== Production DynamoDB → D1 Migration ===")

    tables = args.table.split(",") if args.table else ["blogs", "projects", "admin", "skills", "comments"]

    for t in tables:
        {"blogs": migrate_blogs, "projects": migrate_projects, "admin": migrate_admin,
         "skills": migrate_skills, "comments": migrate_comments}[t](dynamodb, args.dry_run)

    print("\n=== Done ===")


if __name__ == "__main__":
    main()
