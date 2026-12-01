from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.database import get_db
from app.admin_deps import get_current_admin
from app.models import Article, Comment, CommentReport, CommentStatus, ReportStatus, User
from app.routers.admin.common import page_body, paginate

router = APIRouter(prefix="/api/v1/admin/comments", tags=["admin-comments"], dependencies=[Depends(get_current_admin)])

class StatusIn(BaseModel):
    status: CommentStatus

@router.get("")
async def list_comments(q: str | None = None, status: CommentStatus | None = None, page: int = Query(1, ge=1), size: int = Query(5, ge=1, le=100), db: AsyncSession = Depends(get_db)):
    stmt = select(Comment).join(Comment.article).outerjoin(Comment.author).options(
        joinedload(Comment.article), joinedload(Comment.author), selectinload(Comment.reports)
    )
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Comment.body.ilike(like), User.username.ilike(like), Article.title.ilike(like)))
    if status:
        stmt = stmt.where(Comment.status == status.value)
    rows, total = await paginate(db, stmt.order_by(Comment.created_at.desc()), page, size)
    total_all = await db.scalar(select(func.count(Comment.id))) or 0
    pending = await db.scalar(select(func.count(CommentReport.id)).where(CommentReport.status == ReportStatus.pending.value)) or 0
    items = [{
        "id": c.id,
        "content": c.body,
        "author": c.author.username if c.author else "unknown",
        "post_title": c.article.title,
        "status": c.status,
        "created_at": c.created_at,
        "report_reason": c.reports[0].reason if c.reports else None,
    } for c in rows]
    return page_body(items, total, total_all, page, size, pending_reports=pending)

@router.get("/{comment_id}")
async def comment_detail(comment_id: int, db: AsyncSession = Depends(get_db)):
    c = (await db.execute(select(Comment).where(Comment.id == comment_id).options(
        joinedload(Comment.article), joinedload(Comment.author), selectinload(Comment.reports)
    ))).scalars().unique().first()
    if not c:
        raise HTTPException(404, "댓글을 찾을 수 없습니다.")
    return {
        "id": c.id,
        "content": c.body,
        "status": c.status,
        "author": c.author.username if c.author else "unknown",
        "post": {"id": c.article.id, "title": c.article.title},
        "created_at": c.created_at,
        "reports": [{"id": r.id, "reason": r.reason, "status": r.status, "created_at": r.created_at} for r in c.reports],
    }

@router.patch("/{comment_id}/status")
async def set_comment_status(comment_id: int, body: StatusIn, db: AsyncSession = Depends(get_db)):
    c = await db.get(Comment, comment_id)
    if not c:
        raise HTTPException(404, "댓글을 찾을 수 없습니다.")
    c.status = body.status.value
    if body.status != CommentStatus.reported:
        reports = (await db.execute(select(CommentReport).where(CommentReport.comment_id == c.id))).scalars().all()
        for report in reports:
            report.status = ReportStatus.resolved.value
    await db.commit()
    return {"id": c.id, "status": c.status}

@router.delete("/{comment_id}", status_code=204)
async def delete_comment(comment_id: int, db: AsyncSession = Depends(get_db)):
    c = await db.get(Comment, comment_id)
    if not c:
        raise HTTPException(404, "댓글을 찾을 수 없습니다.")
    await db.execute(CommentReport.__table__.delete().where(CommentReport.comment_id == c.id))
    await db.delete(c)
    await db.commit()
