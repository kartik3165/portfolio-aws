
from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_blog_repo
from app.repositories.blog_repo import BlogRepo
from app.schemas.blog import BlogDetail

router = APIRouter(
    prefix="/blog",
    tags=["Blogs"]
)


@router.get("", response_model=list[BlogDetail])
async def all_blogs(repo: BlogRepo = Depends(get_blog_repo)):
    try:
        data = await repo.list_blogs()
        return data
    except Exception:
        raise HTTPException(
            status_code=404, 
            detail="Unable to fetch Blogs"
        )
    
@router.get("/{slug}", response_model=BlogDetail)
async def get_blog(slug: str, repo: BlogRepo = Depends(get_blog_repo)):
    try:
        data = await repo.get_blog(slug, published_only=True)
        if not data:
            raise HTTPException(status_code=404, detail="Blog not found")
        return data
    except Exception:
        raise HTTPException(
            status_code=404, 
            detail="Blog not found"
        )