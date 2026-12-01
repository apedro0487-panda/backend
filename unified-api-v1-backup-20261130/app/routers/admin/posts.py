import re
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.database import get_db
from app.admin_deps import get_current_admin
from app.models import Article, Comment, CommentReport, PostStatus, User, article_favorites, article_tags
from app.routers.admin.common import log_activity, page_body, paginate

router = APIRouter(prefix="/api/v1/admin/posts", tags=["admin-posts"], dependencies=[Depends(get_current_admin)])

class PostCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    content: str
    category: str = "general"
    status: PostStatus = PostStatus.published

class StatusIn(BaseModel):
    status: PostStatus

def to_dict(p: Article):
    return {"id": p.id, "title": p.title, "author": p.author.username if p.author else "unknown", "category": p.category, "view_count": p.view_count, "status": p.status, "created_at": p.created_at}

@router.get("")
async def list_posts(q: str | None = None, status: PostStatus | None = None, page: int = Query(1, ge=1), size: int = Query(5, ge=1, le=100), db: AsyncSession = Depends(get_db)):
    stmt = select(Article).outerjoin(Article.author).options(joinedload(Article.author))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Article.title.ilike(like), User.username.ilike(like)))
    if status:
        stmt = stmt.where(Article.status == status.value)
    rows, total = await paginate(db, stmt.order_by(Article.created_at.desc()), page, size)
    total_all = await db.scalar(select(func.count(Article.id))) or 0
    return page_body([to_dict(p) for p in rows], total, total_all, page, size)

@router.post("", status_code=201)
async def create_post(body: PostCreate, admin: User = Depends(get_current_admin), db: AsyncSession = Depends(get_db)):
    slug_base = re.sub(r"[^a-z0-9]+", "-", body.title.lower()).strip("-") or "article"
    slug = f"{slug_base}-{uuid.uuid4().hex[:8]}"
    p = Article(title=body.title, body=body.content, description=body.category, category=body.category, status=body.status.value, author_id=admin.id, slug=slug)
    db.add(p)
    log_activity(db, "post", "게시글이 등록되었습니다.")
    await db.commit()
    await db.refresh(p, ["author"])
    return to_dict(p)

@router.patch("/{post_id}/status")
async def set_status(post_id: int, body: StatusIn, db: AsyncSession = Depends(get_db)):
    p = (await db.execute(select(Article).where(Article.id == post_id).options(joinedload(Article.author)))).scalars().unique().first()
    if not p:
        raise HTTPException(404, "게시글을 찾을 수 없습니다.")
    p.status = body.status.value
    await db.commit()
    await db.refresh(p, ["author"])
    return to_dict(p)

@router.delete("/{post_id}", status_code=204)
async def delete_post(post_id: int, db: AsyncSession = Depends(get_db)):
    p = await db.get(Article, post_id)
    if not p:
        raise HTTPException(404, "게시글을 찾을 수 없습니다.")
    comment_ids = select(Comment.id).where(Comment.article_id == p.id)
    await db.execute(delete(CommentReport).where(CommentReport.comment_id.in_(comment_ids)))
    await db.execute(delete(Comment).where(Comment.article_id == p.id))
    await db.execute(delete(article_favorites).where(article_favorites.c.article_id == p.id))
    await db.execute(delete(article_tags).where(article_tags.c.article_id == p.id))
    await db.delete(p)
    await db.commit()
