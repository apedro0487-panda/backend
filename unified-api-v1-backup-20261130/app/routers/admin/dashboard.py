from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.database import get_db
from app.admin_deps import get_current_admin
from app.models import ActivityLog, Article, Comment, CommentStatus, User

router = APIRouter(prefix="/api/v1/admin/dashboard", tags=["admin-dashboard"], dependencies=[Depends(get_current_admin)])
KST = ZoneInfo("Asia/Seoul")

def today_start() -> datetime:
    return datetime.now(KST).replace(hour=0, minute=0, second=0, microsecond=0)

def pct(cur: int, prev: int) -> float:
    if prev == 0:
        return 0.0 if cur == 0 else 100.0
    return round((cur - prev) / prev * 100, 1)

async def count(db: AsyncSession, model, *conds) -> int:
    return await db.scalar(select(func.count(model.id)).where(*conds)) or 0

async def signups(db: AsyncSession, start: datetime, end: datetime) -> int:
    return await count(db, User, User.created_at >= start, User.created_at < end, User.deleted_at.is_(None))

@router.get("/stats")
async def stats(db: AsyncSession = Depends(get_db)):
    t0 = today_start()
    result = {}
    for key, model, extra in (("users", User, [User.deleted_at.is_(None)]), ("posts", Article, []), ("comments", Comment, [])):
        total = await count(db, model, *extra)
        before = await count(db, model, model.created_at < t0, *extra)
        result[key] = {"total": total, "change_pct": pct(total, before)}
    today_n = await signups(db, t0, t0 + timedelta(days=1))
    yest_n = await signups(db, t0 - timedelta(days=1), t0)
    result["today_signups"] = {"total": today_n, "change_pct": pct(today_n, yest_n)}
    return result

@router.get("/weekly-signups")
async def weekly_signups(db: AsyncSession = Depends(get_db)):
    t0 = today_start()
    out = []
    for i in range(6, -1, -1):
        day = t0 - timedelta(days=i)
        out.append({"date": day.date().isoformat(), "weekday": day.weekday(), "count": await signups(db, day, day + timedelta(days=1))})
    return out

@router.get("/reported-comments")
async def reported_comments(limit: int = Query(5, ge=1, le=100), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Comment).where(Comment.status == CommentStatus.reported.value)
        .options(joinedload(Comment.article), joinedload(Comment.author))
        .order_by(Comment.created_at.desc()).limit(limit))).scalars().unique().all()
    return [{"id": c.id, "content": c.body, "author": c.author.username if c.author else "unknown", "post_title": c.article.title} for c in rows]

@router.get("/recent-activities")
async def recent_activities(limit: int = Query(5, ge=1, le=100), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(ActivityLog).order_by(ActivityLog.created_at.desc()).limit(limit))).scalars().all()
    return [{"id": a.id, "type": a.type, "message": a.message, "created_at": a.created_at} for a in rows]
