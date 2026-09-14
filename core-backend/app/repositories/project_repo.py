import json
from datetime import datetime

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.db.models import Project


class ProjectRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    @staticmethod
    def _to_summary(p) -> dict:
        tags = json.loads(p.tags) if p.tags else []
        tech = [{"name": t, "purpose": ""} for t in tags] if tags and isinstance(tags[0], str) else tags
        return {
            "id": p.id,
            "slug": p.slug,
            "name": p.title,
            "shortDesc": p.excerpt or "",
            "coverImage": p.image or "",
            "color": "",
            "tech": tech,
            "is_draft": bool(p.is_draft),
        }

    @staticmethod
    def _to_detail(p) -> dict:
        tags = json.loads(p.tags) if p.tags else []
        tech = [{"name": t, "purpose": ""} for t in tags] if tags and isinstance(tags[0], str) else tags
        return {
            "id": p.id,
            "slug": p.slug,
            "name": p.title,
            "subtitle": "",
            "shortDesc": p.excerpt or "",
            "fullDesc": p.content or "",
            "stats": [],
            "problem": "",
            "solution": "",
            "outcome": "",
            "architectureMermaid": None,
            "challenges": [],
            "learnings": [],
            "future": [],
            "tech": tech,
            "coverImage": p.image or "",
            "color": "",
            "github": "",
            "live": "",
            "document": "",
            "features": [],
            "screenshots": json.loads(p.gallery) if p.gallery else [],
            "is_draft": bool(p.is_draft),
            "created_at": p.created_at,
            "updated_at": p.updated_at,
        }

    async def list_projects(self, include_drafts: bool = False, email: str = None):
        stmt = select(Project)
        if not include_drafts:
            stmt = stmt.where(Project.is_draft == 0)
        stmt = stmt.order_by(Project.created_at.desc())
        result = await self.session.execute(stmt)
        projects = result.scalars().all()

        return [self._to_summary(p) for p in projects]

    async def get_project(self, id_or_slug: str, email: str = None, published_only: bool = False):
        stmt = select(Project).where(or_(Project.id == id_or_slug, Project.slug == id_or_slug))
        if published_only:
            stmt = stmt.where(Project.is_draft == 0)
        result = await self.session.execute(stmt)
        project = result.scalar_one_or_none()

        if project:
            return self._to_detail(project)
        return None

    @staticmethod
    def _schema_to_db(data: dict) -> dict:
        """Map schema fields (name, shortDesc, etc.) to DB columns (title, excerpt, etc.)."""
        result = {}
        mapping = {
            "name": "title",
            "shortDesc": "excerpt",
            "fullDesc": "content",
            "coverImage": "image",
        }
        for src, dst in mapping.items():
            if src in data and data[src] is not None:
                result[dst] = data[src]
        if "slug" in data:
            result["slug"] = data["slug"]
        if "is_draft" in data:
            result["is_draft"] = data["is_draft"]
        if "screenshots" in data:
            result["gallery"] = data["screenshots"]
        if "tech" in data:
            result["tags"] = data["tech"]
        return {k: v for k, v in result.items() if v is not None}

    async def create_project(self, project_data: dict, email: str):
        now = datetime.now().isoformat()
        project_id = str(uuid7())
        db_data = self._schema_to_db(project_data)

        new_project = Project(
            id=project_id,
            slug=db_data.get("slug", ""),
            title=db_data.get("title", ""),
            excerpt=db_data.get("excerpt"),
            content=db_data.get("content"),
            image=db_data.get("image"),
            gallery=json.dumps(db_data.get("gallery", [])),
            tags=json.dumps(db_data.get("tags", [])),
            is_draft=1 if db_data.get("is_draft", False) else 0,
            created_at=now,
            updated_at=now,
        )

        self.session.add(new_project)
        await self.session.flush()

        return self._to_detail(new_project)

    async def update_project(self, project_id: str, updates: dict, email: str):
        now = datetime.now().isoformat()
        db_updates = self._schema_to_db(updates)

        stmt = update(Project).where(Project.id == project_id).values(
            **{k: v for k, v in db_updates.items() if k in (
                "slug", "title", "excerpt", "content", "image", "is_draft",
            )},
            updated_at=now,
        )
        if "gallery" in db_updates:
            stmt = stmt.values(gallery=json.dumps(db_updates["gallery"]))
        if "tags" in db_updates:
            stmt = stmt.values(tags=json.dumps(db_updates["tags"]))

        result = await self.session.execute(stmt)

        if result.rowcount == 0:
            return None

        await self.session.flush()
        return await self.get_project(project_id, email)

    async def delete_project(self, project_id: str, email: str):
        stmt = delete(Project).where(Project.id == project_id)
        result = await self.session.execute(stmt)
        return result.rowcount > 0