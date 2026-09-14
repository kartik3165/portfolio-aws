from fastapi import APIRouter, Depends

from app.api.deps import get_profile_repo
from app.repositories.profile_repo import ProfileRepo
from app.schemas.profile import (
    AchievementResponse,
    ExperienceResponse,
    ResearchPaperResponse,
)

router = APIRouter(prefix="", tags=["Profile"])

@router.get("/experience", response_model=ExperienceResponse)
async def get_experience(repo: ProfileRepo = Depends(get_profile_repo)):
    items = await repo.list_experience()
    return {"experience": items}

@router.get("/research_papers", response_model=ResearchPaperResponse)
async def get_research_papers(repo: ProfileRepo = Depends(get_profile_repo)):
    items = await repo.list_papers()
    return {"research_papers": items}

@router.get("/achievements", response_model=AchievementResponse)
async def get_achievements(repo: ProfileRepo = Depends(get_profile_repo)):
    items = await repo.list_achievements()
    return {"achievements": items}


@router.get("/bio")
async def get_bio(repo: ProfileRepo = Depends(get_profile_repo)):
    data = await repo.get_bio()
    return {
        "data": {
            "bio": data
        }
    }