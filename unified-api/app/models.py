"""Unified SQLAlchemy models shared by Client and Admin APIs."""
from enum import Enum

from sqlalchemy import (
    Column, DateTime, ForeignKey, Integer, String, Table, Text,
)
from sqlalchemy.orm import relationship, synonym
from sqlalchemy.sql import func

from app.database import Base


class UserRole(str, Enum):
    user = "user"
    admin = "admin"


class UserStatus(str, Enum):
    active = "active"
    suspended = "suspended"


class ArticleStatus(str, Enum):
    published = "published"
    draft = "draft"
    hidden = "hidden"


# Keep the Admin UI's existing status vocabulary and endpoint payloads.
PostStatus = ArticleStatus


class CommentStatus(str, Enum):
    normal = "normal"
    reported = "reported"
    hidden = "hidden"


class ReportStatus(str, Enum):
    pending = "pending"
    resolved = "resolved"


user_follows = Table(
    "user_follows", Base.metadata,
    Column("follower_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("followed_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
)

article_favorites = Table(
    "article_favorites", Base.metadata,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("article_id", Integer, ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True),
)

article_tags = Table(
    "article_tags", Base.metadata,
    Column("article_id", Integer, ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", Integer, ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    username = Column(String(255), unique=True, index=True, nullable=False)
    # Admin frontend/API historically called username `name`.
    name = synonym("username")
    hashed_password = Column(String(255), nullable=False)
    bio = Column(Text, nullable=True)
    image = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    role = Column(String(20), nullable=False, default="user", server_default="user")
    status = Column(String(20), nullable=False, default="active", server_default="active")
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    articles = relationship("Article", back_populates="author")
    comments = relationship("Comment", back_populates="author")
    followers = relationship(
        "User", secondary=user_follows,
        primaryjoin=id == user_follows.c.followed_id,
        secondaryjoin=id == user_follows.c.follower_id,
        backref="following",
    )
    favorites = relationship("Article", secondary=article_favorites, back_populates="favorited_by")


class Article(Base):
    __tablename__ = "articles"

    id = Column(Integer, primary_key=True, index=True)
    slug = Column(String(255), unique=True, index=True, nullable=False)
    title = Column(String(255), nullable=False)
    description = Column(String(500), nullable=False, default="", server_default="")
    body = Column(Text, nullable=False, default="", server_default="")
    # Admin's legacy API uses `content` for the same Client `body` column.
    content = synonym("body")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), nullable=True)
    # Nullable preserves legacy admin-created records whose author was removed.
    author_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    category = Column(String(50), nullable=False, default="general", server_default="general")
    view_count = Column(Integer, nullable=False, default=0, server_default="0")
    status = Column(String(20), nullable=False, default="published", server_default="published")

    author = relationship("User", back_populates="articles")
    comments = relationship("Comment", back_populates="article", cascade="all, delete-orphan")
    favorited_by = relationship("User", secondary=article_favorites, back_populates="favorites")
    tags = relationship("Tag", secondary=article_tags, back_populates="articles")


# Admin naming compatibility without a second ORM mapping or metadata registry.
Post = Article


class Comment(Base):
    __tablename__ = "comments"

    id = Column(Integer, primary_key=True, index=True)
    body = Column(Text, nullable=False)
    content = synonym("body")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), nullable=True)
    article_id = Column(Integer, ForeignKey("articles.id", ondelete="CASCADE"), nullable=False)
    author_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    status = Column(String(20), nullable=False, default="normal", server_default="normal")

    article = relationship("Article", back_populates="comments")
    author = relationship("User", back_populates="comments")
    reports = relationship("CommentReport", back_populates="comment", cascade="all, delete-orphan")


class Tag(Base):
    __tablename__ = "tags"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), unique=True, index=True, nullable=False)
    articles = relationship("Article", secondary=article_tags, back_populates="tags")


class CommentReport(Base):
    __tablename__ = "comment_reports"
    id = Column(Integer, primary_key=True)
    comment_id = Column(Integer, ForeignKey("comments.id", ondelete="CASCADE"), nullable=False)
    reporter_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reason = Column(String(255), nullable=False)
    status = Column(String(20), nullable=False, default="pending", server_default="pending")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    comment = relationship("Comment", back_populates="reports")


class ActivityLog(Base):
    __tablename__ = "activity_logs"
    id = Column(Integer, primary_key=True)
    type = Column(String(20), nullable=False)
    message = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
