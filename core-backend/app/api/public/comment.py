from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_blog_repo, get_comment_repo
from app.repositories.blog_repo import BlogRepo
from app.repositories.comment_repo import CommentRepo
from app.schemas.blog import Comment, CommentCreate

router = APIRouter(prefix="/comment", tags=["Comments"])


@router.get("/{blogId}", response_model=list[Comment])
async def get_comments(blogId: str, repo: CommentRepo = Depends(get_comment_repo)):
    items = await repo.list_comments(blogId)
    items.sort(key=lambda x: x["timestamp"])
    return items


@router.post("/{blogId}", response_model=Comment)
async def create_comment(
    blogId: str,
    payload: CommentCreate,
    repo: CommentRepo = Depends(get_comment_repo),
    blog_repo: BlogRepo = Depends(get_blog_repo),
):
    # Only published blogs accept comments; store under the canonical id
    blog = await blog_repo.get_blog(blogId, published_only=True)
    if not blog:
        raise HTTPException(status_code=404, detail="Blog not found")
    return await repo.create_comment(blog["id"], payload.name, payload.body)
