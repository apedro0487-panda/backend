from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.core.security import get_password_hash
from app.admin_deps import get_current_admin
from app.models import User, UserRole, UserStatus
from app.routers.admin.common import log_activity, page_body, paginate

router = APIRouter(prefix="/api/v1/admin/users", tags=["admin-users"], dependencies=[Depends(get_current_admin)])

class UserCreate(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=255)
    password: str
    role: UserRole = UserRole.user

class StatusIn(BaseModel):
    status: UserStatus

class RoleIn(BaseModel):
    role: UserRole


def to_dict(u: User):
    return {"id": u.id, "email": u.email, "name": u.username, "role": u.role, "status": u.status, "created_at": u.created_at}

@router.get("")
async def list_users(q: str | None = None, status: UserStatus | None = None, page: int = Query(1, ge=1), size: int = Query(5, ge=1, le=100), db: AsyncSession = Depends(get_db)):
    alive = User.deleted_at.is_(None)
    stmt = select(User).where(alive)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(User.username.ilike(like), User.email.ilike(like)))
    if status:
        stmt = stmt.where(User.status == status.value)
    rows, total = await paginate(db, stmt.order_by(User.created_at.desc()), page, size)
    total_all = await db.scalar(select(func.count(User.id)).where(alive)) or 0
    return page_body([to_dict(u) for u in rows], total, total_all, page, size)

@router.post("", status_code=201)
async def create_user(body: UserCreate, db: AsyncSession = Depends(get_db)):
    duplicate = await db.execute(select(User).where(or_(User.email == body.email, User.username == body.name)))
    if duplicate.scalars().first():
        raise HTTPException(409, "이미 사용 중인 이메일 또는 사용자 이름입니다.")
    u = User(email=body.email, username=body.name, role=body.role.value, status="active", hashed_password=get_password_hash(body.password))
    db.add(u)
    log_activity(db, "signup", "새로운 회원이 가입했습니다.")
    await db.commit()
    await db.refresh(u)
    return to_dict(u)

@router.get("/{user_id}")
async def get_user(user_id: int, db: AsyncSession = Depends(get_db)):
    u = await db.get(User, user_id)
    if not u or u.deleted_at:
        raise HTTPException(404, "회원을 찾을 수 없습니다.")
    return to_dict(u)

@router.patch("/{user_id}/role")
async def set_role(user_id: int, body: RoleIn, admin: User = Depends(get_current_admin), db: AsyncSession = Depends(get_db)):
    u = await db.get(User, user_id)
    if not u or u.deleted_at:
        raise HTTPException(404, "회원을 찾을 수 없습니다.")
    if u.id == admin.id and body.role.value != "admin":
        raise HTTPException(400, "자기 자신의 관리자 권한은 변경할 수 없습니다.")
    u.role = body.role.value
    await db.commit()
    await db.refresh(u)
    return to_dict(u)

@router.patch("/{user_id}/status")
async def set_status(user_id: int, body: StatusIn, admin: User = Depends(get_current_admin), db: AsyncSession = Depends(get_db)):
    u = await db.get(User, user_id)
    if not u or u.deleted_at:
        raise HTTPException(404, "회원을 찾을 수 없습니다.")
    if u.id == admin.id:
        raise HTTPException(400, "자기 자신은 정지할 수 없습니다.")
    u.status = body.status.value
    await db.commit()
    return to_dict(u)

@router.delete("/{user_id}", status_code=204)
async def delete_user(user_id: int, admin: User = Depends(get_current_admin), db: AsyncSession = Depends(get_db)):
    u = await db.get(User, user_id)
    if not u or u.deleted_at:
        raise HTTPException(404, "회원을 찾을 수 없습니다.")
    if u.id == admin.id:
        raise HTTPException(400, "자기 자신은 삭제할 수 없습니다.")
    u.deleted_at = datetime.now(timezone.utc)
    log_activity(db, "withdraw", "회원이 탈퇴했습니다.")
    await db.commit()
