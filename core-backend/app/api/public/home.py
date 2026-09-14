from fastapi import APIRouter, Depends

from app.api.deps import (
    get_blog_repo,
    get_profile_repo,
    get_project_repo,
    get_skills_repo,
)
from app.repositories.blog_repo import BlogRepo
from app.repositories.profile_repo import ProfileRepo
from app.repositories.project_repo import ProjectRepo
from app.repositories.skills_repo import SkillsRepo

router = APIRouter(prefix="/home", tags=["Home"])


_INTERNAL_KEYS = ("created_at", "updated_at", "updated_by")


def _strip(item):
    if isinstance(item, dict):
        for key in _INTERNAL_KEYS:
            item.pop(key, None)
    return item


@router.get("")
async def get_home_data(
    profile_repo: ProfileRepo = Depends(get_profile_repo),
    skills_repo: SkillsRepo = Depends(get_skills_repo),
    project_repo: ProjectRepo = Depends(get_project_repo),
    blog_repo: BlogRepo = Depends(get_blog_repo)
):
    bio = await profile_repo.get_bio()
    skills = await skills_repo.get_skills()
    projects = await project_repo.list_projects()
    blogs = await blog_repo.list_blogs()
    return {
        "data": {
            "bio": _strip(bio),
            "skills": skills.get("skills", []),
            "projects": [_strip(p) for p in projects],
            "blogs": [_strip(b) for b in blogs],
        }
    }