
"""Safely create the configured initial administrator account.

Existing accounts are never promoted, reactivated, or undeleted automatically.
"""

import asyncio
import os

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.security import get_password_hash
from app.database import AsyncSessionLocal
from app.models import User

EMAIL = os.getenv("ADMIN_EMAIL", "admin@example.com").strip().lower()
PASSWORD = os.getenv("ADMIN_PASSWORD", "")
NAME = os.getenv("ADMIN_NAME", "Site Administrator").strip()


async def main() -> None:
    async with AsyncSessionLocal() as db:
        user = (
            await db.execute(select(User).where(User.email == EMAIL))
        ).scalars().first()

        if user:
            print(
                "Configured administrator account already exists. "
                "No account changes were made."
            )
            return

        if not PASSWORD or len(PASSWORD) < 12:
            raise RuntimeError(
                "A new ADMIN_PASSWORD of at least 12 characters "
                "is required to create the initial administrator."
            )

        user = User(
            email=EMAIL,
            username=NAME,
            hashed_password=get_password_hash(PASSWORD),
            role="admin",
            status="active",
        )

        db.add(user)

        try:
            await db.commit()
            print("Initial administrator account created successfully.")
        except IntegrityError:
            await db.rollback()

            existing = (
                await db.execute(select(User).where(User.email == EMAIL))
            ).scalars().first()

            if existing:
                print(
                    "Administrator account was created by another process. "
                    "No existing account was modified."
                )
                return

            raise


if __name__ == "__main__":
    asyncio.run(main())
