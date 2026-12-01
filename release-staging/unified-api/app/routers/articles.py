from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models, schemas
from app.database import get_db
from app.dependencies import get_current_user, get_optional_current_user

router = APIRouter(prefix="/articles", tags=["Articles"])


async def format_article_response(
    article: models.Article,
    db: AsyncSession,
    current_user: Optional[models.User],
    include_body: bool = True,
) -> dict:
    await db.refresh(article, ["author", "tags", "favorited_by"])

    is_favorited = False
    is_following = False

    if current_user:
        is_favorited = any(u.id == current_user.id for u in article.favorited_by)
        follow_stmt = select(models.user_follows).where(
            models.user_follows.c.follower_id == current_user.id,
            models.user_follows.c.followed_id == article.author_id,
        )
        following_res = await db.execute(follow_stmt)
        is_following = following_res.first() is not None

    payload = {
        "slug": article.slug,
        "title": article.title,
        "description": article.description,
        "tagList": [t.name for t in article.tags],
        "createdAt": article.created_at,
        "updatedAt": article.updated_at or article.created_at,
        "favorited": is_favorited,
        "favoritesCount": len(article.favorited_by),
        "author": {
            "username": article.author.username,
            "bio": article.author.bio,
            "image": article.author.image,
            "following": is_following,
        },
    }
    if include_body:
        payload["body"] = article.body
    return payload


# 1. 게시글 작성 (POST /articles)  ← 수정된 함수
@router.post(
    "",
    response_model=schemas.ArticleResponseWrapper,
    status_code=status.HTTP_201_CREATED,
)
async def create_article(
    article_in: schemas.ArticleCreateWrapper,
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    data = article_in.article
    author_id = current_user.id  # commit 전에 미리 저장

    slug_base = data.title.lower().replace(" ", "-")
    unique_slug = f"{slug_base}-{str(uuid.uuid4())[:8]}"

    db_tags = []
    for tag_name in data.tagList:
        result = await db.execute(select(models.Tag).where(models.Tag.name == tag_name))
        tag = result.scalars().first()
        if not tag:
            tag = models.Tag(name=tag_name)
            db.add(tag)
            await db.flush()  # commit 대신 flush (마지막에 한 번만 commit)
        db_tags.append(tag)

    new_article = models.Article(
        slug=unique_slug,
        title=data.title,
        description=data.description,
        body=data.body,
        author_id=author_id,
        tags=db_tags,
    )
    db.add(new_article)
    await db.commit()
    await db.refresh(new_article)
    await db.refresh(current_user)  # commit 후 current_user 다시 불러오기

    return {
        "article": await format_article_response(new_article, db, current_user)
    }


# 2. 피드 조회 (GET /articles/feed) -> /{slug} 보다 반드시 위에 위치
@router.get("/feed", response_model=schemas.ArticleListResponseWrapper)
async def get_feed(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    follow_stmt = select(models.user_follows.c.followed_id).where(
        models.user_follows.c.follower_id == current_user.id
    )
    follow_result = await db.execute(follow_stmt)
    followed_ids = follow_result.scalars().all()

    if not followed_ids:
        return {"articles": [], "articlesCount": 0}

    count_stmt = (
        select(func.count())
        .select_from(models.Article)
        .join(models.User)
        .where(
            models.Article.author_id.in_(followed_ids),
            models.Article.status == "published",
            models.User.status == "active",
            models.User.deleted_at.is_(None),
        )
    )
    count_result = await db.execute(count_stmt)
    total_count = count_result.scalar() or 0

    stmt = (
        select(models.Article)
        .join(models.User)
        .where(
            models.Article.author_id.in_(followed_ids),
            models.Article.status == "published",
            models.User.status == "active",
            models.User.deleted_at.is_(None),
        )
        .order_by(models.Article.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    result = await db.execute(stmt)
    articles = result.scalars().all()

    articles_data = [
        await format_article_response(article, db, current_user, include_body=False)
        for article in articles
    ]
    return {"articles": articles_data, "articlesCount": total_count}


# 3. 게시글 전체 목록 조회 (GET /articles)
@router.get("", response_model=schemas.ArticleListResponseWrapper)
async def list_articles(
    tag: str | None = None,
    author: str | None = None,
    favorited: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: Optional[models.User] = Depends(get_optional_current_user),
):
    stmt = select(models.Article).join(models.User).where(models.Article.status == "published", models.User.status == "active", models.User.deleted_at.is_(None))

    if tag:
        stmt = stmt.join(models.Article.tags).where(models.Tag.name == tag)
    if author:
        stmt = stmt.where(models.User.username == author)
    if favorited:
        favorite_user = await db.execute(select(models.User.id).where(models.User.username == favorited))
        favorite_user_id = favorite_user.scalar_one_or_none()
        if favorite_user_id is None:
            return {'articles': [], 'articlesCount': 0}
        favorite_article_ids = select(models.article_favorites.c.article_id).where(models.article_favorites.c.user_id == favorite_user_id)
        stmt = stmt.where(models.Article.id.in_(favorite_article_ids))

    stmt = stmt.order_by(models.Article.created_at.desc()).offset(offset).limit(limit)

    result = await db.execute(stmt)
    articles = result.scalars().all()

    count_stmt = select(func.count()).select_from(models.Article).join(models.User).where(models.Article.status == "published", models.User.status == "active", models.User.deleted_at.is_(None))
    if tag:
        count_stmt = count_stmt.join(models.Article.tags).where(models.Tag.name == tag)
    if author:
        count_stmt = count_stmt.where(models.User.username == author)
    if favorited:
        favorite_user_id_result = await db.execute(select(models.User.id).where(models.User.username == favorited))
        count_favorite_user_id = favorite_user_id_result.scalar_one_or_none()
        if count_favorite_user_id is None:
            return {'articles': [], 'articlesCount': 0}
        count_stmt = count_stmt.where(models.Article.id.in_(select(models.article_favorites.c.article_id).where(models.article_favorites.c.user_id == count_favorite_user_id)))
    count_result = await db.execute(count_stmt)
    total_count = count_result.scalar() or 0

    articles_data = [
        await format_article_response(article, db, current_user, include_body=False)
        for article in articles
    ]
    return {"articles": articles_data, "articlesCount": total_count}


# 4. 게시글 단일 조회 (GET /articles/{slug})
@router.get("/{slug}", response_model=schemas.ArticleResponseWrapper)
async def get_article(
    slug: str,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[models.User] = Depends(get_optional_current_user),
):
    result = await db.execute(select(models.Article).join(models.User).where(models.Article.slug == slug, models.Article.status == "published", models.User.status == "active", models.User.deleted_at.is_(None)))
    article = result.scalars().first()
    if not article:
        raise HTTPException(status_code=404, detail="Article not found")

    return {
        "article": await format_article_response(article, db, current_user)
    }


# 5. 게시글 수정 (PUT /articles/{slug})
@router.put("/{slug}", response_model=schemas.ArticleResponseWrapper)
async def update_article(
    slug: str,
    article_in: schemas.ArticleUpdateWrapper,
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    result = await db.execute(select(models.Article).where(models.Article.slug == slug))
    article = result.scalars().first()

    if not article:
        raise HTTPException(status_code=404, detail="Article not found")

    if article.author_id != current_user.id:
        raise HTTPException(
            status_code=403, detail="Not authorized to update this article"
        )

    data = article_in.article
    # Load the existing collection explicitly before replacing it. With an
    # AsyncSession, implicit lazy loading during relationship assignment can
    # trigger MissingGreenlet and return a 500 response.
    if data.tagList is not None:
        await db.refresh(article, ["tags"])

    if data.title is not None:
        article.title = data.title
        article.slug = f"{data.title.lower().replace(' ', '-')}-{uuid.uuid4().hex[:8]}"
    if data.description is not None:
        article.description = data.description
    if data.body is not None:
        article.body = data.body
    if data.tagList is not None:
        normalized = list(dict.fromkeys(tag.strip() for tag in data.tagList if tag.strip()))
        tags = []
        for tag_name in normalized:
            result = await db.execute(select(models.Tag).where(models.Tag.name == tag_name))
            tag = result.scalars().first()
            if tag is None:
                tag = models.Tag(name=tag_name)
                db.add(tag)
                await db.flush()
            tags.append(tag)
        article.tags = tags

    await db.commit()
    await db.refresh(article)

    return {
        "article": await format_article_response(article, db, current_user)
    }


# 6. 게시글 삭제 (DELETE /articles/{slug})
@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_article(
    slug: str,
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    result = await db.execute(select(models.Article).where(models.Article.slug == slug))
    article = result.scalars().first()

    if not article:
        raise HTTPException(status_code=404, detail="Article not found")

    if article.author_id != current_user.id:
        raise HTTPException(
            status_code=403, detail="Not authorized to delete this article"
        )

    # Explicitly clear dependent rows for databases created before FK cascade rules.
    comment_ids = select(models.Comment.id).where(models.Comment.article_id == article.id)
    await db.execute(delete(models.CommentReport).where(models.CommentReport.comment_id.in_(comment_ids)))
    await db.execute(delete(models.Comment).where(models.Comment.article_id == article.id))
    await db.execute(delete(models.article_favorites).where(models.article_favorites.c.article_id == article.id))
    await db.execute(delete(models.article_tags).where(models.article_tags.c.article_id == article.id))
    await db.delete(article)
    await db.commit()
    return None


# 7. 게시글 좋아요 (POST /articles/{slug}/favorite)
@router.post("/{slug}/favorite", response_model=schemas.ArticleResponseWrapper)
async def favorite_article(
    slug: str,
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    result = await db.execute(select(models.Article).where(models.Article.slug == slug))
    article = result.scalars().first()
    if not article:
        raise HTTPException(status_code=404, detail="Article not found")

    stmt = select(models.article_favorites).where(
        models.article_favorites.c.user_id == current_user.id,
        models.article_favorites.c.article_id == article.id,
    )
    existing = await db.execute(stmt)
    if not existing.first():
        await db.execute(
            insert(models.article_favorites).values(
                user_id=current_user.id, article_id=article.id
            )
        )
        await db.commit()

    return {
        "article": await format_article_response(article, db, current_user)
    }


# 8. 게시글 좋아요 취소 (DELETE /articles/{slug}/favorite)
@router.delete("/{slug}/favorite", response_model=schemas.ArticleResponseWrapper)
async def unfavorite_article(
    slug: str,
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    result = await db.execute(select(models.Article).where(models.Article.slug == slug))
    article = result.scalars().first()
    if not article:
        raise HTTPException(status_code=404, detail="Article not found")

    await db.execute(
        delete(models.article_favorites).where(
            models.article_favorites.c.user_id == current_user.id,
            models.article_favorites.c.article_id == article.id,
        )
    )
    await db.commit()

    return {
        "article": await format_article_response(article, db, current_user)
    }
