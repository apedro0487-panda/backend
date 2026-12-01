"""Create or promote the configured initial administrator account."""
import asyncio
import os

from sqlalchemy import select

from app.core.security import get_password_hash
from app.database import AsyncSessionLocal
from app.models import User

EMAIL = os.getenv("ADMIN_EMAIL", "admin@example.com").strip().lower()
PASSWORD = os.getenv("ADMIN_PASSWORD", "")
NAME = os.getenv("ADMIN_NAME", "Site Administrator").strip()


async def main() -> None:
    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).where(User.email == EMAIL))).scalars().first()
        if user:
            changed = False
            if user.role != "admin":
                user.role = "admin"
                changed = True
            if user.deleted_at is not None:
                user.deleted_at = None
                changed = True
            if user.status != "active":
                user.status = "active"
                changed = True
            # Do not silently overwrite an existing administrator password.
            if changed:
                await db.commit()
                print(f"관리자 권한/상태 확인 완료: {EMAIL}")
            else:
                print(f"관리자 계정이 이미 존재합니다: {EMAIL}")
            return

        if not PASSWORD or len(PASSWORD) < 12:
            raise RuntimeError("새 ADMIN_PASSWORD는 12자 이상이어야 합니다.")

        user = User(
            email=EMAIL,
            username=NAME,
            hashed_password=get_password_hash(PASSWORD),
            role="admin",
            status="active",
        )
        db.add(user)
        await db.commit()
        print(f"초기 관리자 계정 생성 완료: {EMAIL}")


if __name__ == "__main__":
    asyncio.run(main())
