import asyncio

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models import User


async def make_admin():
    email = "admin@example.com"

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(User).where(User.email == email)
        )
        user = result.scalars().first()

        if user is None:
            print("해당 이메일의 계정을 찾을 수 없습니다.")
            return

        user.role = "admin"

        await db.commit()
        await db.refresh(user)

        print("관리자 권한 설정 완료!")
        print("이메일:", user.email)
        print("역할:", user.role)


if __name__ == "__main__":
    asyncio.run(make_admin())