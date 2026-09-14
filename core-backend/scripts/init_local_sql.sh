#!/usr/bin/env bash
set -euo pipefail

# Initialize local SQLite database with alembic migrations and seed data
# Usage: ./scripts/init_local_sql.sh

cd "$(dirname "$0")/.."

echo "==> Removing old database file..."
rm -f portfolio.db

echo "==> Running alembic migrations..."
uv run alembic upgrade head

echo "==> Seeding bio data..."
uv run python -c "
import asyncio
from app.db.database import init_db, get_session_factory
from app.repositories.profile_repo import ProfileRepo
from app.core.config import settings

async def seed():
    await init_db()
    factory = get_session_factory()
    async with factory() as session:
        repo = ProfileRepo(session)
        bio_data = {
            'summary': 'Full-stack developer passionate about building scalable web applications.',
            'about': 'I specialize in Python, TypeScript, and cloud infrastructure.',
            'story': 'Started coding at 14, now building production systems.',
            'highlights': ['AWS', 'FastAPI', 'React', 'Docker']
        }
        await repo.update_bio(bio_data, 'system')
    print('Bio seeded successfully')

asyncio.run(seed())
"

echo "==> Local database ready at portfolio.db"