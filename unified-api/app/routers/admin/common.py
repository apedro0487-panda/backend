from math import ceil
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import ActivityLog


async def paginate(db: AsyncSession, stmt, page: int, size: int):
    total_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
    total = await db.scalar(total_stmt) or 0
    rows = (await db.execute(stmt.offset((page - 1) * size).limit(size))).scalars().unique().all()
    return rows, total


def page_body(items, total, total_all, page, size, **extra):
    return {
        "items": items,
        "total": total,
        "total_all": total_all,
        "page": page,
        "size": size,
        "pages": ceil(total / size) if total else 0,
        **extra,
    }


def log_activity(db: AsyncSession, type_: str, message: str) -> None:
    db.add(ActivityLog(type=type_, message=message))
