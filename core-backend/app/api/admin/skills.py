from fastapi import APIRouter, Depends

from app.api.deps import get_skills_repo
from app.core.security import get_current_email
from app.repositories.skills_repo import SkillsRepo
from app.schemas.skill import SkillAdd, SkillRemove, SkillsResponse

router = APIRouter(prefix="/skill", tags=["Skills"])

@router.post("/add", response_model=SkillsResponse)
async def add_skill(
    payload: SkillAdd, 
    email: str = Depends(get_current_email),
    repo: SkillsRepo = Depends(get_skills_repo)
):
    return await repo.add_skill(payload.skill, email)


@router.post("/remove", response_model=SkillsResponse)
async def remove_skill(
    payload: SkillRemove, 
    email: str = Depends(get_current_email),
    repo: SkillsRepo = Depends(get_skills_repo)
):
    return await repo.remove_skill(payload.skill, email)