
from fastapi import APIRouter, Depends

from app.api.deps import get_comment_repo
from app.repositories.comment_repo import CommentRepo
from app.schemas.blog import Comment, CommentCreate

router = APIRouter(prefix="/comment", tags=["Comments"])


@router.get("/{blogId}", response_model=list[Comment])
async def get_comments(blogId: str, repo: CommentRepo = Depends(get_comment_repo)):
    items = await repo.list_comments(blogId)
    items.sort(key=lambda x: x["timestamp"])
    return items


@router.post("/{blogId}", response_model=Comment)
async def create_comment(blogId: str, payload: CommentCreate, repo: CommentRepo = Depends(get_comment_repo)):
    item = await repo.create_comment(blogId, payload.name, payload.body)
    return item