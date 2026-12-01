from typing import Optional

from fastapi import Depends, HTTPException
from fastapi.security import APIKeyHeader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models
from app.core.security import decode_access_token
from app.database import get_db

api_key_header = APIKeyHeader(name="Authorization", auto_error=False)


def _extract_token(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    value = authorization.strip()
    parts = value.split(" ", 1)
    if len(parts) == 2 and parts[0].lower() in {"token", "bearer"}:
        return parts[1].strip()
    return value


async def find_user_by_subject(db: AsyncSession, subject: object) -> Optional[models.User]:
    if subject is None:
        return None
    value = str(subject).strip()
    if not value:
        return None
    if value.isdigit():
        result = await db.execute(select(models.User).where(models.User.id == int(value)))
        user = result.scalars().first()
        if user:
            return user
    result = await db.execute(select(models.User).where(models.User.email == value))
    user = result.scalars().first()
    if user:
        return user
    result = await db.execute(select(models.User).where(models.User.username == value))
    return result.scalars().first()


async def get_current_user(
    authorization: Optional[str] = Depends(api_key_header),
    db: AsyncSession = Depends(get_db),
) -> models.User:
    token = _extract_token(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payload = decode_access_token(token)
    if not payload or "sub" not in payload:
        raise HTTPException(status_code=401, detail="Invalid token")
    user = await find_user_by_subject(db, payload["sub"])
    if not user or user.deleted_at:
        raise HTTPException(status_code=401, detail="User not found")
    if user.status != "active":
        raise HTTPException(status_code=403, detail="This account is suspended")
    return user


async def get_optional_current_user(
    authorization: Optional[str] = Depends(api_key_header),
    db: AsyncSession = Depends(get_db),
) -> Optional[models.User]:
    token = _extract_token(authorization)
    if not token:
        return None
    payload = decode_access_token(token)
    if not payload or "sub" not in payload:
        return None
    user = await find_user_by_subject(db, payload["sub"])
    if not user or user.deleted_at or user.status != "active":
        return None
    return user
