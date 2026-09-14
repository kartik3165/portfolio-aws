import json
from datetime import datetime

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.db.models import Blog


class BlogRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_blogs(self, include_drafts: bool = False, email: str = None):
        stmt = select(Blog)
        if not include_drafts:
            stmt = stmt.where(Blog.is_draft == 0)
        stmt = stmt.order_by(Blog.created_at.desc())
        result = await self.session.execute(stmt)
        blogs = result.scalars().all()
        
        return [
            {
                "id": b.id,
                "slug": b.slug,
                "title": b.title,
                "excerpt": b.excerpt,
                "author": b.author,
                "date": b.date,
                "readtime": b.readtime,
                "image": b.image,
                "gallery": json.loads(b.gallery) if b.gallery else [],
                "tags": json.loads(b.tags) if b.tags else [],
                "content": b.content,
                "is_draft": bool(b.is_draft),
                "created_at": b.created_at,
                "updated_at": b.updated_at,
            }
            for b in blogs
        ]

    async def get_blog(self, id_or_slug: str, email: str = None, published_only: bool = False):
        stmt = select(Blog).where(or_(Blog.id == id_or_slug, Blog.slug == id_or_slug))
        if published_only:
            stmt = stmt.where(Blog.is_draft == 0)
        result = await self.session.execute(stmt)
        blog = result.scalar_one_or_none()
        
        if blog:
            return {
                "id": blog.id,
                "slug": blog.slug,
                "title": blog.title,
                "excerpt": blog.excerpt,
                "author": blog.author,
                "date": blog.date,
                "readtime": blog.readtime,
                "image": blog.image,
                "gallery": json.loads(blog.gallery) if blog.gallery else [],
                "tags": json.loads(blog.tags) if blog.tags else [],
                "content": blog.content,
                "is_draft": bool(blog.is_draft),
                "created_at": blog.created_at,
                "updated_at": blog.updated_at,
            }
        return None

    async def create_blog(self, blog: dict, email: str):
        now = datetime.now().isoformat()
        blog_id = str(uuid7())

        new_blog = Blog(
            id=blog_id,
            slug=blog["slug"],
            title=blog["title"],
            excerpt=blog["excerpt"],
            author=blog["author"],
            date=blog["date"],
            readtime=blog["readtime"],
            image=blog.get("image"),
            gallery=json.dumps(blog.get("gallery", [])),
            tags=json.dumps(blog["tags"]),
            content=blog["content"],
            is_draft=1 if blog.get("is_draft", False) else 0,
            created_at=now,
            updated_at=now,
        )
        
        self.session.add(new_blog)
        await self.session.flush()
        
        return {
            "id": new_blog.id,
            "slug": new_blog.slug,
            "title": new_blog.title,
            "excerpt": new_blog.excerpt,
            "author": new_blog.author,
            "date": new_blog.date,
            "readtime": new_blog.readtime,
            "image": new_blog.image,
            "gallery": json.loads(new_blog.gallery) if new_blog.gallery else [],
            "tags": json.loads(new_blog.tags) if new_blog.tags else [],
            "content": new_blog.content,
            "is_draft": bool(new_blog.is_draft),
            "created_at": new_blog.created_at,
            "updated_at": new_blog.updated_at,
        }

    async def update_blog(self, blog_id: str, updates: dict, email: str):
        now = datetime.now().isoformat()
        
        # Resolve ID if slug is passed
        real_id = blog_id
        current_blog = await self.get_blog(blog_id, email)
        if current_blog and current_blog.get('id'):
            real_id = current_blog.get('id')
        elif not current_blog:
            return None
        
        update_data = {"updated_at": now}
        field_mapping = {
            "title": "title",
            "slug": "slug",
            "excerpt": "excerpt",
            "author": "author",
            "date": "date",
            "readtime": "readtime",
            "image": "image",
            "gallery": "gallery",
            "tags": "tags",
            "content": "content",
            "is_draft": "is_draft",
        }
        
        for field, attr in field_mapping.items():
            if field in updates and updates[field] is not None:
                if field in ("gallery", "tags"):
                    update_data[attr] = json.dumps(updates[field])
                elif field == "is_draft":
                    update_data[attr] = 1 if updates[field] else 0
                else:
                    update_data[attr] = updates[field]
        
        stmt = update(Blog).where(Blog.id == real_id).values(**update_data)
        result = await self.session.execute(stmt)
        
        if result.rowcount == 0:
            return None
        
        await self.session.flush()
        
        return await self.get_blog(real_id, email)

    async def delete_blog(self, blog_id: str, email: str):
        stmt = delete(Blog).where(Blog.id == blog_id)
        result = await self.session.execute(stmt)
        return result.rowcount > 0