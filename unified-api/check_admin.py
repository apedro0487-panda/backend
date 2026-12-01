import asyncio

from sqlalchemy import select
from app.database import AsyncSessionLocal
from app.models import User


async def check_admin():
    email = "admin@example.com"

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(User).where(User.email == email)
        )
        user = result.scalars().first()

        if user is None:
            print("계정을 찾을 수 없습니다.")
        else:
            print("계정 확인 성공!")
            print("이메일:", user.email)
            print("현재 역할:", user.role)
            print("계정 상태:", user.status)


if __name__ == "__main__":
    asyncio.run(check_admin())