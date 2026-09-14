
from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_project_repo
from app.core.security import get_current_email
from app.repositories.project_repo import ProjectRepo
from app.schemas.project import (
    ProjectCreate,
    ProjectDelete,
    ProjectDetailAdmin,
    ProjectSummaryAdmin,
    ProjectUpdate,
)

router = APIRouter(
    prefix="/projects",
    tags=["Projects"]
)

@router.get("", response_model=list[ProjectSummaryAdmin])
async def list_all_projects(
    email: str = Depends(get_current_email),
    repo: ProjectRepo = Depends(get_project_repo)
):
    try:
        return await repo.list_projects(include_drafts=True, email=email)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("", response_model=ProjectDetailAdmin)
async def create_project(
    project: ProjectCreate, 
    email: str = Depends(get_current_email),
    repo: ProjectRepo = Depends(get_project_repo)
):
    try:
        return await repo.create_project(project.model_dump(), email)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.put("/{id}", response_model=ProjectDetailAdmin)
async def update_project(
    id: str, 
    project: ProjectUpdate, 
    email: str = Depends(get_current_email),
    repo: ProjectRepo = Depends(get_project_repo)
):
    try:
        updated = await repo.update_project(id, project.model_dump(), email)
        if not updated:
            raise HTTPException(status_code=404, detail="Project not found")
        return updated
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.delete("/{id}")
async def delete_project(
    id: str, 
    payload: ProjectDelete | None = None, 
    email: str = Depends(get_current_email),
    repo: ProjectRepo = Depends(get_project_repo)
):
    try:
        await repo.delete_project(id, email)
        return {"message": "Project deleted successfully"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))