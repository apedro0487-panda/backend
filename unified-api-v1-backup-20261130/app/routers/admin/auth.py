from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.core.security import create_access_token, verify_password
from app.admin_deps import get_current_admin
from app.models import User

router = APIRouter(prefix="/api/v1/admin/auth", tags=["admin-auth"])


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class UserBrief(BaseModel):
    id: int
    email: str
    name: str
    model_config = {"from_attributes": True}


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserBrief


@router.post("/login", response_model=TokenOut)
async def login(body: LoginIn, db: AsyncSession = Depends(get_db)):
    user = (await db.execute(select(User).where(User.email == body.email))).scalars().first()
    if not user or user.deleted_at or not verify_password(body.password, user.hashed_password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "이메일 또는 비밀번호가 올바르지 않습니다.")
    if user.status != "active":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "정지된 계정입니다.")
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "관리자 계정이 아닙니다.")
    # Use the same JWT signing key and subject convention as the Client API.
    return TokenOut(access_token=create_access_token({"sub": user.email}), user=user)


@router.get("/me", response_model=UserBrief)
async def me(admin: User = Depends(get_current_admin)):
    return admin
