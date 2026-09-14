
from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_project_repo
from app.repositories.project_repo import ProjectRepo
from app.schemas.project import ProjectDetail, ProjectSummary

router = APIRouter(
    prefix="/projects",
    tags=["Projects"]
)

@router.get("", response_model=list[ProjectSummary])
async def get_projects(repo: ProjectRepo = Depends(get_project_repo)):
    return await repo.list_projects()

@router.get("/{slug}", response_model=ProjectDetail)
async def get_project(slug: str, repo: ProjectRepo = Depends(get_project_repo)):
    project = await repo.get_project(slug, published_only=True)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project