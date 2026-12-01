"""V2 tables. Additive only; V1 tables are not modified."""
from sqlalchemy import Column, Integer, String, Text, DateTime, Boolean, ForeignKey, Numeric, JSON, UniqueConstraint, Index
from sqlalchemy.sql import func
from sqlalchemy.dialects.postgresql import JSONB
from app.database import Base

class RoleGrant(Base):
    __tablename__ = "user_role_grants"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(30), nullable=False)
    __table_args__ = (UniqueConstraint("user_id", "role", name="uq_user_role_grant"),)

class ContentSource(Base):
    __tablename__ = "v2_content_sources"
    id = Column(Integer, primary_key=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    name = Column(String(160), nullable=False)
    source_type = Column(String(20), nullable=False) # static_html,dynamic_html,rss,api
    allowed_host = Column(String(255), nullable=False)
    entry_url = Column(Text, nullable=False)
    category = Column(String(80), default="general", nullable=False)
    schedule_minutes = Column(Integer, default=60, nullable=False)
    publishing_mode = Column(String(20), default="manual", nullable=False)
    config = Column(JSON, default=dict, nullable=False)
    enabled = Column(Boolean, default=False, nullable=False)
    tested_at = Column(DateTime(timezone=True))
    request_interval_seconds = Column(Integer, default=5, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

class ImportedContent(Base):
    __tablename__ = "v2_imported_content"
    id = Column(Integer, primary_key=True)
    source_id = Column(Integer, ForeignKey("v2_content_sources.id", ondelete="CASCADE"), nullable=False, index=True)
    canonical_url = Column(Text, nullable=False)
    fingerprint = Column(String(64), nullable=False)
    title = Column(String(500), nullable=False)
    body = Column(Text, default="", nullable=False)
    excerpt = Column(Text, default="", nullable=False)
    author = Column(String(255))
    published_at = Column(DateTime(timezone=True))
    source_name = Column(String(160), nullable=False)
    category = Column(String(80), nullable=False)
    tags = Column(JSONB, default=list, nullable=False)
    image_url = Column(Text)
    rights_info = Column(Text, default="Link and excerpt only; reuse permission not verified", nullable=False)
    status = Column(String(20), default="pending", nullable=False)
    article_id = Column(Integer, ForeignKey("articles.id", ondelete="SET NULL"))
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    __table_args__ = (UniqueConstraint("source_id","canonical_url",name="uq_import_source_url"), UniqueConstraint("source_id","fingerprint",name="uq_import_source_fingerprint"))

class IngestionJob(Base):
    __tablename__ = "v2_ingestion_jobs"
    id = Column(Integer, primary_key=True)
    source_id = Column(Integer, ForeignKey("v2_content_sources.id", ondelete="SET NULL"), index=True)
    celery_task_id = Column(String(100), index=True)
    status = Column(String(30), default="queued", nullable=False)
    attempt_count = Column(Integer, default=0, nullable=False)
    imported_count = Column(Integer, default=0, nullable=False)
    skipped_count = Column(Integer, default=0, nullable=False)
    error_detail = Column(Text)
    started_at = Column(DateTime(timezone=True))
    finished_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

class Advertiser(Base):
    __tablename__ = "v2_advertisers"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    company_name = Column(String(180), nullable=False)
    virtual_balance = Column(Numeric(14,4), default=0, nullable=False)
    approved = Column(Boolean, default=False, nullable=False)

class Publisher(Base):
    __tablename__ = "v2_publishers"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    site_name = Column(String(180), nullable=False)
    domain = Column(String(255), nullable=False)
    approved = Column(Boolean, default=False, nullable=False)

class Campaign(Base):
    __tablename__ = "v2_campaigns"
    id = Column(Integer, primary_key=True)
    advertiser_id = Column(Integer, ForeignKey("v2_advertisers.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(180), nullable=False)
    starts_at = Column(DateTime(timezone=True), nullable=False)
    ends_at = Column(DateTime(timezone=True), nullable=False)
    total_budget = Column(Numeric(14,4), nullable=False)
    daily_budget = Column(Numeric(14,4), nullable=False)
    spent_total = Column(Numeric(14,4), default=0, nullable=False)
    spent_today = Column(Numeric(14,4), default=0, nullable=False)
    budget_day = Column(String(10))
    pricing_model = Column(String(3), nullable=False) # CPC / CPM
    unit_rate = Column(Numeric(14,4), nullable=False)
    targets = Column(JSON, default=dict, nullable=False)
    status = Column(String(20), default="pending", nullable=False)
    approved = Column(Boolean, default=False, nullable=False)

class Creative(Base):
    __tablename__ = "v2_ad_creatives"
    id = Column(Integer, primary_key=True)
    campaign_id = Column(Integer, ForeignKey("v2_campaigns.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(180), nullable=False)
    body = Column(Text, default="", nullable=False)
    image_url = Column(Text)
    destination_url = Column(Text, nullable=False)
    width = Column(Integer, default=300, nullable=False)
    height = Column(Integer, default=250, nullable=False)
    approved = Column(Boolean, default=False, nullable=False)

class Placement(Base):
    __tablename__ = "v2_placements"
    id = Column(Integer, primary_key=True)
    publisher_id = Column(Integer, ForeignKey("v2_publishers.id", ondelete="CASCADE"), nullable=False, index=True)
    public_id = Column(String(64), unique=True, nullable=False, index=True)
    name = Column(String(100), nullable=False)
    placement_type = Column(String(30), nullable=False)
    formats = Column(JSON, default=list, nullable=False)
    allowed_origins = Column(JSON, default=list, nullable=False)
    approved = Column(Boolean, default=False, nullable=False)
    active = Column(Boolean, default=True, nullable=False)

class AdEvent(Base):
    __tablename__ = "v2_ad_events"
    id = Column(Integer, primary_key=True)
    event_id = Column(String(64), unique=True, nullable=False)
    event_type = Column(String(20), nullable=False)
    campaign_id = Column(Integer, ForeignKey("v2_campaigns.id"), nullable=False, index=True)
    creative_id = Column(Integer, ForeignKey("v2_ad_creatives.id"), nullable=False)
    placement_id = Column(Integer, ForeignKey("v2_placements.id"), nullable=False)
    publisher_id = Column(Integer, ForeignKey("v2_publishers.id"), nullable=False)
    billable = Column(Boolean, default=False, nullable=False)
    reported = Column(Boolean, default=False, nullable=False)
    charge = Column(Numeric(14,4), default=0, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

class LedgerEntry(Base):
    __tablename__ = "v2_ad_ledger"
    id = Column(Integer, primary_key=True)
    event_id = Column(String(64), unique=True, nullable=False)
    campaign_id = Column(Integer, ForeignKey("v2_campaigns.id"), nullable=False, index=True)
    advertiser_id = Column(Integer, ForeignKey("v2_advertisers.id"), nullable=False)
    publisher_id = Column(Integer, ForeignKey("v2_publishers.id"), nullable=False)
    charge = Column(Numeric(14,4), nullable=False)
    publisher_revenue = Column(Numeric(14,4), nullable=False)
    platform_revenue = Column(Numeric(14,4), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class InvalidAdEvent(Base):
    __tablename__ = "v2_invalid_ad_events"
    id = Column(Integer, primary_key=True)
    event_id = Column(String(128))
    reason = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
