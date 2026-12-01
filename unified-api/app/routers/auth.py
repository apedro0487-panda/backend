from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app import models, schemas
from app.database import get_db
from app.core.security import get_password_hash, verify_password, create_access_token
from app.dependencies import get_current_user

router = APIRouter(prefix="/users", tags=["Authentication"])


# 1. 회원가입 (POST /users)
@router.post(
    "", response_model=schemas.UserResponseWrapper, status_code=status.HTTP_201_CREATED
)
async def register(
    user_in: schemas.UserRegisterWrapper, db: AsyncSession = Depends(get_db)
):
    data = user_in.user

    # 이메일 또는 유저네임 중복 검사
    existing = await db.execute(
        select(models.User).where(
            (models.User.email == data.email) | (models.User.username == data.username)
        )
    )
    if existing.scalars().first():
        raise HTTPException(status_code=422, detail="Email or username already exists")

    # 유저 생성 및 저장
    new_user = models.User(
        email=data.email,
        username=data.username,
        hashed_password=get_password_hash(data.password),
    )
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)

    # 토큰 발급 (이메일을 subject로 사용)
    token = create_access_token({"sub": new_user.email})

    return {
        "user": {
            "email": new_user.email,
            "token": token,
            "username": new_user.username,
            "bio": new_user.bio,
            "image": new_user.image,
            "role": new_user.role,
        }
    }


# 2. 로그인 (POST /users/login)
@router.post("/login", response_model=schemas.UserResponseWrapper)
async def login(user_in: schemas.UserLoginWrapper, db: AsyncSession = Depends(get_db)):
    data = user_in.user

    result = await db.execute(
        select(models.User).where(models.User.email == data.email)
    )
    user = result.scalars().first()

    if not user or not verify_password(data.password, user.hashed_password):
        raise HTTPException(status_code=422, detail="Incorrect email or password")

    if getattr(user, "deleted_at", None) or getattr(user, "status", "active") != "active":
        raise HTTPException(status_code=403, detail="This account is unavailable")

    token = create_access_token({"sub": user.email})

    return {
        "user": {
            "email": user.email,
            "token": token,
            "username": user.username,
            "bio": user.bio,
            "image": user.image,
            "role": user.role,
        }
    }


# 내 정보 조회 (GET /user)
@router.get(
    "/user", response_model=schemas.UserCurrentResponseWrapper
)  # 주의: prefix가 /users라서 실제 경로는 /users/user가 되지만, 나중에 수정 가능
async def get_current_user_info(current_user: models.User = Depends(get_current_user)):
    token = create_access_token({"sub": current_user.email})
    return {
        "user": {
            "email": current_user.email,
            "token": token,
            "username": current_user.username,
            "bio": current_user.bio,
            "image": current_user.image,
            "role": current_user.role,
        }
    }


# 내 정보 수정 로직: canonical 및 legacy 경로에서 동일하게 사용
async def apply_user_update(
    user_in: schemas.UserUpdateWrapper,
    db: AsyncSession,
    current_user: models.User,
):
    data = user_in.user
    provided_fields = data.model_fields_set

    # 이메일/사용자 이름 중복 검사 (본인 계정은 제외)
    if data.email is not None and data.email != current_user.email:
        duplicate = await db.execute(
            select(models.User).where(
                models.User.email == data.email,
                models.User.id != current_user.id,
            )
        )
        if duplicate.scalars().first():
            raise HTTPException(status_code=422, detail="Email already exists")

    if data.username is not None and data.username != current_user.username:
        duplicate = await db.execute(
            select(models.User).where(
                models.User.username == data.username,
                models.User.id != current_user.id,
            )
        )
        if duplicate.scalars().first():
            raise HTTPException(status_code=422, detail="Username already exists")

    if data.email is not None:
        current_user.email = data.email
    if data.username is not None:
        current_user.username = data.username

    # bio/image는 명시적으로 null 또는 빈 값이 전달되면 기존 값을 지울 수 있어야 함.
    if "bio" in provided_fields:
        current_user.bio = data.bio
    if "image" in provided_fields:
        current_user.image = data.image
    if data.password:
        current_user.hashed_password = get_password_hash(data.password)

    await db.commit()
    await db.refresh(current_user)
    token = create_access_token({"sub": current_user.email})
    return {
        "user": {
            "email": current_user.email,
            "token": token,
            "username": current_user.username,
            "bio": current_user.bio,
            "image": current_user.image,
        }
    }


@router.put("/user", response_model=schemas.UserCurrentResponseWrapper)
async def update_current_user(
    user_in: schemas.UserUpdateWrapper,
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    return await apply_user_update(user_in, db, current_user)


# Canonical RealWorld API paths (/api/user) in addition to legacy (/api/users/user).
from fastapi import APIRouter as _APIRouter
canonical_router = _APIRouter(tags=["Authentication"])

@canonical_router.get("/user", response_model=schemas.UserCurrentResponseWrapper)
async def get_current_user_canonical(current_user: models.User = Depends(get_current_user)):
    token = create_access_token({"sub": current_user.email})
    return {
    "user": {
        "email": current_user.email,
        "token": token,
        "username": current_user.username,
        "bio": current_user.bio,
        "image": current_user.image,
        "role": current_user.role,
    }
}

@canonical_router.put("/user", response_model=schemas.UserCurrentResponseWrapper)
async def update_current_user_canonical(
    user_in: schemas.UserUpdateWrapper,
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    return await apply_user_update(user_in, db, current_user)
