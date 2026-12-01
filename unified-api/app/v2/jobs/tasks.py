import os, uuid, logging, re
import httpx
from datetime import datetime, timezone
from app.v2.jobs.celery_app import celery
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert
from app.v2.models import ContentSource, ImportedContent, IngestionJob
from app.v2.ingestion.service import fetch_source
from app.models import Article, Tag
log=logging.getLogger(__name__)
class TransientSourceError(Exception):
    pass
def sync_url():
    return os.getenv("DATABASE_URL","postgresql+asyncpg://postgres:local-development-password@db:5432/realworld").replace("+asyncpg","+psycopg2")
def engine(): return create_engine(sync_url(),pool_pre_ping=True)
@celery.task(name="app.v2.jobs.tasks.schedule_sources")
def schedule_sources():
    with Session(engine()) as db:
        sources=db.scalars(select(ContentSource).where(ContentSource.enabled.is_(True))).all()
        now=datetime.now(timezone.utc)
        for src in sources:
            latest=db.scalar(select(IngestionJob).where(IngestionJob.source_id==src.id).order_by(IngestionJob.id.desc()).limit(1))
            if latest and latest.status in ("queued","running"): continue
            if latest and latest.created_at and (now-latest.created_at).total_seconds() < src.schedule_minutes*60: continue
            job=IngestionJob(source_id=src.id,status="queued"); db.add(job); db.commit(); db.refresh(job)
            task=ingest_source.delay(src.id,job.id); job.celery_task_id=task.id; db.commit()
@celery.task(bind=True, name="app.v2.jobs.tasks.ingest_source", autoretry_for=(TimeoutError,ConnectionError,httpx.TimeoutException,httpx.NetworkError,TransientSourceError), retry_backoff=True, retry_backoff_max=300, retry_kwargs={"max_retries":3})
def ingest_source(self, source_id, job_id=None):
    with Session(engine()) as db:
        source=db.scalar(select(ContentSource).where(ContentSource.id==source_id).with_for_update())
        job=db.get(IngestionJob,job_id) if job_id else None
        if not source or not source.enabled:
            if job:
                job.status="failed"; job.error_detail="Source missing or disabled"; job.finished_at=datetime.now(timezone.utc); db.commit()
            return {"status":"skipped"}
        if job is None:
            job=IngestionJob(source_id=source_id)
            db.add(job); db.commit(); db.refresh(job)
        active_count=db.scalar(select(func.count(IngestionJob.id)).where(IngestionJob.source_id==source_id,IngestionJob.status.in_(["queued","running"]),IngestionJob.id!=job.id)) or 0
        if active_count:
            job.status="failed"; job.error_detail="Another ingestion run is active for this source"; job.finished_at=datetime.now(timezone.utc); db.commit()
            return {"status":"skipped","reason":"overlapping run"}
        job.celery_task_id=self.request.id; job.status="running"; job.attempt_count=self.request.retries+1; job.started_at=datetime.now(timezone.utc); db.commit()
        try:
            try:
                records=fetch_source(source)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in (408,429) or exc.response.status_code>=500:
                    raise TransientSourceError(f"Transient upstream HTTP status {exc.response.status_code}") from exc
                raise
            imported=skipped=0
            for r in records:
                existing=db.scalar(select(ImportedContent).where(ImportedContent.source_id==source.id,ImportedContent.canonical_url==r["url"]))
                if existing: skipped+=1; continue
                permitted_full = bool((source.config or {}).get("rights_confirmed") and (source.config or {}).get("content_mode") == "full")
                safe_body = r["body"] if permitted_full else r["body"][:500]
                item=ImportedContent(source_id=source.id,canonical_url=r["url"],fingerprint=r["fingerprint"],title=r["title"],body=safe_body,excerpt=r["body"][:500],author=r.get("author"),published_at=r.get("published_at"),source_name=source.name,category=source.category,tags=r.get("tags",[]),image_url=r.get("image_url"),rights_info=("Full text reuse permission explicitly confirmed in source configuration" if permitted_full else "Excerpt and original link only; full republication requires permission"),status="pending")
                try:
                    with db.begin_nested():
                        db.add(item); db.flush()
                        if source.publishing_mode=="automatic":
                            tag_objects=[]
                            for tag_name in item.tags or []:
                                tag=db.scalar(select(Tag).where(Tag.name==tag_name))
                                if tag is None:
                                    tag=Tag(name=tag_name); db.add(tag); db.flush()
                                tag_objects.append(tag)
                            article=Article(slug="import-"+uuid.uuid4().hex[:20],title=item.title[:255],description=item.excerpt[:500],body=item.body,category=source.category,status="published",author_id=source.created_by_user_id,tags=tag_objects)
                            db.add(article); db.flush(); item.article_id=article.id; item.status="published"
                    imported+=1
                except Exception:
                    skipped+=1
            job.status="partially_succeeded" if imported and skipped else "succeeded"; job.imported_count=imported; job.skipped_count=skipped; job.finished_at=datetime.now(timezone.utc); db.commit()
            return {"status":job.status,"imported":imported,"skipped":skipped}
        except Exception as exc:
            db.rollback()
            job=db.get(IngestionJob,job.id)
            job.status="failed"; job.error_detail=re.sub(r"https?://[^\\s]+","[source URL]",str(exc))[:1000]; job.finished_at=datetime.now(timezone.utc); db.commit()
            log.error("ingestion_failed job_id=%s source_id=%s error_type=%s",job.id,source_id,type(exc).__name__)
            raise
