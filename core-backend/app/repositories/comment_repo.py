from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.db.models import Comment


class CommentRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_comments(self, blog_id: str):
        stmt = select(Comment).where(Comment.blog_id == blog_id).order_by(Comment.created_at.desc())
        result = await self.session.execute(stmt)
        comments = result.scalars().all()
        
        return [
            {
                "id": c.id,
                "name": c.name,
                "body": c.body,
                "date": c.date,
                "timestamp": c.created_at,
            }
            for c in comments
        ]

    async def create_comment(self, blog_id: str, name: str, body: str):
        now = datetime.now(UTC)
        comment_id = str(uuid7())

        new_comment = Comment(
            id=comment_id,
            blog_id=blog_id,
            name=name,
            body=body,
            date=now.strftime("%d %b %Y"),
            created_at=now.isoformat(),
        )
        
        self.session.add(new_comment)
        await self.session.flush()
        
        return {
            "id": new_comment.id,
            "name": new_comment.name,
            "body": new_comment.body,
            "date": new_comment.date,
            "timestamp": new_comment.created_at,
        }

    async def delete_comment(self, blog_id: str, comment_id: str, email: str):
        stmt = delete(Comment).where(Comment.id == comment_id, Comment.blog_id == blog_id)
        result = await self.session.execute(stmt)
        return result.rowcount > 0