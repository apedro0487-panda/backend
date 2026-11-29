"""Normalize Client and Admin legacy schemas into one shared schema.

Revision ID: 0002_unified_schema
Revises: 0001_initial_schema
"""
from alembic import op
from sqlalchemy import inspect, text
import sqlalchemy as sa
import uuid

revision = "0002_unified_schema"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def _columns(table_name):
    inspector = inspect(op.get_bind())
    if not inspector.has_table(table_name):
        return set()
    return {column["name"] for column in inspector.get_columns(table_name)}


def _rename_table(old, new):
    tables = set(inspect(op.get_bind()).get_table_names())
    if old in tables and new not in tables:
        op.rename_table(old, new)


def _rename_column(table_name, old, new):
    cols = _columns(table_name)
    if old in cols and new not in cols:
        op.alter_column(table_name, old, new_column_name=new)


def _add(table_name, name, column):
    if name not in _columns(table_name):
        op.add_column(table_name, column)


def upgrade() -> None:
    bind = op.get_bind()
    tables_before = set(inspect(bind).get_table_names())
    comments_used_legacy_post_id = "post_id" in _columns("comments")
    legacy_posts_rows = []
    if "posts" in tables_before and "articles" in tables_before:
        # A stale Admin migration could have created `posts` before the Client
        # created `articles`. Preserve any records in that table by copying
        # them into the canonical articles table below.
        legacy_posts_rows = bind.execute(text("SELECT * FROM posts ORDER BY id")).mappings().all()

    # Convert the original Admin names to the canonical Client names.
    _rename_table("posts", "articles")
    _rename_column("users", "name", "username")
    _rename_column("articles", "content", "body")
    _rename_column("comments", "content", "body")
    _rename_column("comments", "post_id", "article_id")

    # Add any Client/Admin fields absent from either legacy schema.
    user_columns = [
        ("username", sa.Column("username", sa.String(255), nullable=True)),
        ("bio", sa.Column("bio", sa.Text(), nullable=True)),
        ("image", sa.Column("image", sa.String(), nullable=True)),
        ("created_at", sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True)),
        ("role", sa.Column("role", sa.String(20), server_default="user", nullable=True)),
        ("status", sa.Column("status", sa.String(20), server_default="active", nullable=True)),
        ("deleted_at", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True)),
    ]
    for name, column in user_columns:
        _add("users", name, column)

    article_columns = [
        ("slug", sa.Column("slug", sa.String(255), nullable=True)),
        ("description", sa.Column("description", sa.String(500), server_default="", nullable=True)),
        ("body", sa.Column("body", sa.Text(), server_default="", nullable=True)),
        ("created_at", sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True)),
        ("updated_at", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True)),
        ("author_id", sa.Column("author_id", sa.Integer(), nullable=True)),
        ("category", sa.Column("category", sa.String(50), server_default="general", nullable=True)),
        ("view_count", sa.Column("view_count", sa.Integer(), server_default="0", nullable=True)),
        ("status", sa.Column("status", sa.String(20), server_default="published", nullable=True)),
    ]
    for name, column in article_columns:
        _add("articles", name, column)

    comment_columns = [
        ("body", sa.Column("body", sa.Text(), server_default="", nullable=True)),
        ("article_id", sa.Column("article_id", sa.Integer(), nullable=True)),
        ("author_id", sa.Column("author_id", sa.Integer(), nullable=True)),
        ("created_at", sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True)),
        ("updated_at", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True)),
        ("status", sa.Column("status", sa.String(20), server_default="normal", nullable=True)),
    ]
    for name, column in comment_columns:
        _add("comments", name, column)

    # Create Client relation tables and any absent auxiliary Admin tables.
    from app.database import Base
    from app import models  # noqa: F401
    Base.metadata.create_all(bind=bind)

    # Backfill required values before adding unique indexes/NOT NULL constraints.
    user_cols = _columns("users")
    if "name" in user_cols:
        bind.execute(text("UPDATE users SET username = COALESCE(NULLIF(username, ''), NULLIF(name, ''), split_part(email, '@', 1), 'user-' || id::text)"))
    else:
        bind.execute(text("UPDATE users SET username = COALESCE(NULLIF(username, ''), split_part(email, '@', 1), 'user-' || id::text)"))
    bind.execute(text("UPDATE users SET role = COALESCE(role, 'user'), status = COALESCE(status, 'active'), created_at = COALESCE(created_at, now())"))

    bind.execute(text("UPDATE articles SET slug = COALESCE(NULLIF(slug, ''), 'article-' || id::text), description = COALESCE(description, category, ''), body = COALESCE(body, ''), category = COALESCE(category, 'general'), view_count = COALESCE(view_count, 0), status = COALESCE(status, 'published'), created_at = COALESCE(created_at, now())"))
    bind.execute(text("UPDATE comments SET body = COALESCE(body, ''), status = COALESCE(status, 'normal'), created_at = COALESCE(created_at, now())"))

    # If both legacy `posts` and canonical `articles` existed, copy the legacy
    # rows without overwriting Client records. Keep the old table as a backup.
    legacy_id_map = {}
    for legacy in legacy_posts_rows:
        old_id = legacy["id"]
        category = legacy.get("category") or "general"
        slug = f"legacy-post-{old_id}-{uuid.uuid4().hex[:8]}"
        result = bind.execute(text("""
            INSERT INTO articles
                (slug, title, description, body, created_at, updated_at,
                 author_id, category, view_count, status)
            VALUES
                (:slug, :title, :description, :body, :created_at, :updated_at,
                 :author_id, :category, :view_count, :status)
            RETURNING id
        """), {
            "slug": slug,
            "title": legacy.get("title") or f"Imported post {old_id}",
            "description": category,
            "body": legacy.get("content") or legacy.get("body") or "",
            "created_at": legacy.get("created_at"),
            "updated_at": legacy.get("updated_at"),
            "author_id": legacy.get("author_id"),
            "category": category,
            "view_count": legacy.get("view_count") or 0,
            "status": legacy.get("status") or "published",
        })
        legacy_id_map[old_id] = result.scalar_one()

    if comments_used_legacy_post_id:
        for old_id, new_id in legacy_id_map.items():
            bind.execute(text("UPDATE comments SET article_id = :new_id WHERE article_id = :old_id"), {"new_id": new_id, "old_id": old_id})
        # The renamed column may still carry its old FK to `posts`.
        comment_fks = inspect(bind).get_foreign_keys("comments")
        old_post_fks = [fk for fk in comment_fks if fk.get("referred_table") == "posts"]
        for fk in old_post_fks:
            if fk.get("name"):
                op.drop_constraint(fk["name"], "comments", type_="foreignkey")
        has_article_fk = any(fk.get("referred_table") == "articles" and "article_id" in (fk.get("constrained_columns") or []) for fk in comment_fks)
        if old_post_fks and not has_article_fk:
            op.create_foreign_key("fk_comments_article_id_articles", "comments", "articles", ["article_id"], ["id"], ondelete="CASCADE")

    # Make duplicate usernames deterministic rather than aborting migration.
    bind.execute(text("WITH ranked AS (SELECT id, username, ROW_NUMBER() OVER (PARTITION BY username ORDER BY id) AS rn FROM users) UPDATE users u SET username = u.username || '-' || u.id::text FROM ranked r WHERE u.id = r.id AND r.rn > 1"))
    bind.execute(text("WITH ranked AS (SELECT id, slug, ROW_NUMBER() OVER (PARTITION BY slug ORDER BY id) AS rn FROM articles) UPDATE articles a SET slug = a.slug || '-' || a.id::text FROM ranked r WHERE a.id = r.id AND r.rn > 1"))

    op.alter_column("users", "username", type_=sa.String(255), existing_nullable=True)
    bind.execute(text("ALTER TABLE users ALTER COLUMN username SET NOT NULL"))
    bind.execute(text("ALTER TABLE users ALTER COLUMN role SET NOT NULL"))
    bind.execute(text("ALTER TABLE users ALTER COLUMN status SET NOT NULL"))
    bind.execute(text("ALTER TABLE users ALTER COLUMN created_at SET NOT NULL"))
    bind.execute(text("ALTER TABLE articles ALTER COLUMN slug SET NOT NULL"))
    bind.execute(text("ALTER TABLE articles ALTER COLUMN category SET NOT NULL"))
    bind.execute(text("ALTER TABLE articles ALTER COLUMN view_count SET NOT NULL"))
    bind.execute(text("ALTER TABLE articles ALTER COLUMN status SET NOT NULL"))
    bind.execute(text("ALTER TABLE articles ALTER COLUMN created_at SET NOT NULL"))
    bind.execute(text("ALTER TABLE articles ALTER COLUMN description SET NOT NULL"))
    bind.execute(text("ALTER TABLE articles ALTER COLUMN body SET NOT NULL"))
    bind.execute(text("ALTER TABLE comments ALTER COLUMN body SET NOT NULL"))
    bind.execute(text("ALTER TABLE comments ALTER COLUMN status SET NOT NULL"))
    bind.execute(text("ALTER TABLE comments ALTER COLUMN created_at SET NOT NULL"))

    bind.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_username ON users (username)"))
    bind.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email ON users (email)"))
    bind.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_articles_slug ON articles (slug)"))
    bind.execute(text("CREATE INDEX IF NOT EXISTS ix_articles_id ON articles (id)"))
    bind.execute(text("CREATE INDEX IF NOT EXISTS ix_comments_id ON comments (id)"))
    bind.execute(text("CREATE INDEX IF NOT EXISTS ix_activity_logs_created_at ON activity_logs (created_at)"))


def downgrade() -> None:
    # Deliberately non-destructive: reverse renames can break either frontend
    # and may lose data. Restore a pre-migration database backup if required.
    pass
