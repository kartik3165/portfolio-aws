from collections.abc import AsyncGenerator

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_session_factory


async def get_session() -> AsyncGenerator[AsyncSession]:
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def get_blog_repo(session: AsyncSession = Depends(get_session)):
    from app.repositories.blog_repo import BlogRepo
    return BlogRepo(session)


async def get_project_repo(session: AsyncSession = Depends(get_session)):
    from app.repositories.project_repo import ProjectRepo
    return ProjectRepo(session)


async def get_comment_repo(session: AsyncSession = Depends(get_session)):
    from app.repositories.comment_repo import CommentRepo
    return CommentRepo(session)


async def get_skills_repo(session: AsyncSession = Depends(get_session)):
    from app.repositories.skills_repo import SkillsRepo
    return SkillsRepo(session)


async def get_profile_repo(session: AsyncSession = Depends(get_session)):
    from app.repositories.profile_repo import ProfileRepo
    return ProfileRepo(session)


async def get_auth_repo(session: AsyncSession = Depends(get_session)):
    from app.repositories.auth_repo import AuthRepo
    return AuthRepo(session)