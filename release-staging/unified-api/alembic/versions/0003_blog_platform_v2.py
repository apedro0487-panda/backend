"""Additive V2 content, jobs, advertising, SDK and ledger tables.
Revision ID: 0003_blog_platform_v2
Revises: 0002_unified_schema
"""
from alembic import op
from app.database import Base
from app.v2 import models  # noqa: F401
revision = "0003_blog_platform_v2"
down_revision = "0002_unified_schema"
branch_labels = None
depends_on = None

def upgrade():
    # Add only newly declared V2 tables; preserve all V1 data and schema.
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)

def downgrade():
    # Deliberately non-destructive; restore from a backup for rollback.
    pass
