from fastapi import APIRouter, Depends

from app.api.deps import get_skills_repo
from app.repositories.skills_repo import SkillsRepo
from app.schemas.skill import SkillsResponse

router = APIRouter(prefix="/skill", tags=["Skills"])

@router.get("", response_model=SkillsResponse)
async def get_skills(repo: SkillsRepo = Depends(get_skills_repo)):
    return await repo.get_skills()