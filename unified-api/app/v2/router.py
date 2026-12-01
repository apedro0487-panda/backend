"""V2 APIs. Existing V1 routers and contracts are left intact."""
import secrets, uuid
from datetime import datetime, timezone, date
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import urlparse
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import select, func, and_, case
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.dependencies import get_current_user
from app.admin_deps import get_current_admin
from app.models import User, Article, Tag
from app.v2.models import *
from app.v2.jobs.tasks import ingest_source
from app.v2.ingestion.service import fetch_source
from app.v2.advertising.accounting import quantize_money, event_charge, split_revenue

router=APIRouter(tags=["V2 Platform"])
def admin(u): 
    if u.role!="admin": raise HTTPException(403,"Administrator role required")
def money(v): return Decimal(v).quantize(Decimal("0.0001"),rounding=ROUND_HALF_UP)

class SourceIn(BaseModel):
    name:str; source_type:str; allowed_host:str; entry_url:str; category:str="general"
    schedule_minutes:int=Field(60,ge=1); publishing_mode:str="manual"; config:dict={}
    enabled:bool=False; request_interval_seconds:int=Field(5,ge=1,le=3600)
class CampaignIn(BaseModel):
    name:str; starts_at:datetime; ends_at:datetime
    total_budget:Decimal=Field(gt=0); daily_budget:Decimal=Field(gt=0)
    pricing_model:str; unit_rate:Decimal=Field(gt=0); targets:dict={}
class CreativeIn(BaseModel):
    title:str; body:str=""; image_url:HttpUrl|None=None; destination_url:HttpUrl
    width:int=Field(300,gt=0,le=2000); height:int=Field(250,gt=0,le=2000)
class PublisherIn(BaseModel):
    site_name:str; domain:str
class PlacementIn(BaseModel):
    name:str; placement_type:str; formats:list[str]=["300x250"]
    allowed_origins:list[str]=[]
class EventIn(BaseModel):
    event_id:str; event_type:str

@router.get("/api/v2/health")
async def v2_health(): return {"status":"ok","version":"2.0"}

# Content sources and durable jobs
@router.post("/api/v2/admin/sources")
async def create_source(data:SourceIn, db:AsyncSession=Depends(get_db), u:User=Depends(get_current_admin)):
    admin(u)
    if data.source_type not in {"static_html","dynamic_html","rss","api"} or data.publishing_mode not in {"manual","automatic"}: raise HTTPException(422,"Invalid source type or publishing mode")
    host=urlparse(data.entry_url).hostname
    if not host or (host.lower()!=data.allowed_host.lower() and not host.lower().endswith("."+data.allowed_host.lower())): raise HTTPException(422,"Entry URL must match allowed_host")
    if data.enabled: raise HTTPException(422,"Create disabled, test the source, then enable it")
    obj=ContentSource(**data.model_dump(exclude={"enabled"}),enabled=False,created_by_user_id=u.id); db.add(obj); await db.commit(); await db.refresh(obj); return {"source_id":obj.id,"enabled":obj.enabled}
@router.get("/api/v2/admin/sources")
async def list_sources(db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    rows=(await db.scalars(select(ContentSource).order_by(ContentSource.id.desc()))).all()
    return [{"id":x.id,"name":x.name,"type":x.source_type,"enabled":x.enabled,"mode":x.publishing_mode} for x in rows]
@router.patch("/api/v2/admin/sources/{sid}")
async def update_source(sid:int,data:dict,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    obj=await db.get(ContentSource,sid)
    if not obj: raise HTTPException(404,"Source not found")
    allowed={"name","source_type","allowed_host","entry_url","category","schedule_minutes","publishing_mode","config","enabled","request_interval_seconds"}
    config_changed=any(k in data for k in ("entry_url","allowed_host","source_type","config"))
    if data.get("enabled") is True and (not obj.tested_at or config_changed):
        raise HTTPException(409,"Test the current source configuration successfully before enabling it")
    if "source_type" in data and data["source_type"] not in {"static_html","dynamic_html","rss","api"}:
        raise HTTPException(422,"Invalid source type")
    if "publishing_mode" in data and data["publishing_mode"] not in {"manual","automatic"}:
        raise HTTPException(422,"Invalid publishing mode")
    if "schedule_minutes" in data and int(data["schedule_minutes"]) < 1:
        raise HTTPException(422,"schedule_minutes must be at least 1")
    new_host=data.get("allowed_host",obj.allowed_host)
    new_url=data.get("entry_url",obj.entry_url)
    parsed=urlparse(new_url)
    if not parsed.hostname or (parsed.hostname.lower()!=new_host.lower() and not parsed.hostname.lower().endswith("."+new_host.lower())):
        raise HTTPException(422,"Entry URL must match allowed_host")
    if config_changed:
        obj.tested_at=None
        obj.enabled=False
    for k,v in data.items():
        if k in allowed: setattr(obj,k,v)
    await db.commit(); return {"updated":True}
@router.post("/api/v2/admin/sources/{sid}/test")
async def test_source(sid:int,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    obj=await db.get(ContentSource,sid)
    if not obj: raise HTTPException(404,"Source not found")
    try:
        rows=fetch_source(obj); obj.tested_at=datetime.now(timezone.utc); await db.commit()
        return {"ok":True,"count":len(rows),"preview":rows[:3]}
    except Exception as e: raise HTTPException(400,str(e)[:300])
@router.post("/api/v2/admin/sources/{sid}/run",status_code=202)
async def run_source(sid:int,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    source=await db.get(ContentSource,sid)
    if not source: raise HTTPException(404,"Source not found")
    if not source.enabled: raise HTTPException(409,"Enable the tested source before running it")
    latest=await db.scalar(select(IngestionJob).where(IngestionJob.source_id==sid).order_by(IngestionJob.id.desc()).limit(1))
    if latest and latest.status in {"queued","running"}: raise HTTPException(409,"An ingestion job is already active for this source")
    if latest and latest.created_at and (datetime.now(timezone.utc)-latest.created_at).total_seconds()<source.request_interval_seconds: raise HTTPException(429,"Per-source request interval has not elapsed")
    job=IngestionJob(source_id=sid,status="queued"); db.add(job); await db.commit(); await db.refresh(job)
    task=ingest_source.delay(sid,job.id); job.celery_task_id=task.id; await db.commit()
    return {"job_id":job.id,"task_id":task.id,"status":"queued"}
@router.get("/api/v2/admin/jobs")
async def jobs(db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    rows=(await db.scalars(select(IngestionJob).order_by(IngestionJob.id.desc()).limit(100))).all()
    return [{"id":j.id,"source_id":j.source_id,"status":j.status,"attempts":j.attempt_count,"imported":j.imported_count,"skipped":j.skipped_count,"error":j.error_detail} for j in rows]
@router.get("/api/v2/admin/imports")
async def imports(status_filter:str="pending",db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    rows=(await db.scalars(select(ImportedContent).where(ImportedContent.status==status_filter).order_by(ImportedContent.id.desc()).limit(100))).all()
    return [{"id":x.id,"title":x.title,"excerpt":x.excerpt,"source":x.source_name,"url":x.canonical_url,"status":x.status} for x in rows]
@router.post("/api/v2/admin/imports/{iid}/approve")
async def approve_import(iid:int,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    x=await db.get(ImportedContent,iid)
    if not x: raise HTTPException(404,"Import not found")
    if x.article_id: return {"article_id":x.article_id,"status":"published"}
    source=await db.get(ContentSource,x.source_id)
    tag_objects=[]
    for tag_name in x.tags or []:
        tag=await db.scalar(select(Tag).where(Tag.name==tag_name))
        if tag is None:
            tag=Tag(name=tag_name); db.add(tag); await db.flush()
        tag_objects.append(tag)
    a=Article(slug="import-"+uuid.uuid4().hex[:20],title=x.title[:255],description=x.excerpt[:500],body=x.body,category=x.category,status="published",author_id=source.created_by_user_id if source else u.id,tags=tag_objects)
    db.add(a); await db.flush(); x.article_id=a.id; x.status="published"; await db.commit(); return {"article_id":a.id,"status":"published"}
@router.patch("/api/v2/admin/imports/{iid}")
async def edit_import(iid:int,data:dict,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    x=await db.get(ImportedContent,iid)
    if not x: raise HTTPException(404,"Import not found")
    if x.status not in {"pending","published"}: raise HTTPException(409,"Only pending or published imports can be edited")
    if "title" in data: x.title=str(data["title"])[:500]
    if "body" in data:
        import nh3
        x.body=nh3.clean(str(data["body"]),tags=set(),attributes={})[:10000]
        x.excerpt=x.body[:500]
    await db.commit(); return {"updated":True}
@router.post("/api/v2/admin/imports/{iid}/unpublish")
async def unpublish_import(iid:int,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    x=await db.get(ImportedContent,iid)
    if not x: raise HTTPException(404,"Import not found")
    if x.article_id:
        article=await db.get(Article,x.article_id)
        if article: article.status="hidden"
    x.status="unpublished"; await db.commit(); return {"status":"unpublished","history_retained":True}

@router.post("/api/v2/admin/jobs/{job_id}/retry",status_code=202)
async def retry_job(job_id:int,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    old=await db.get(IngestionJob,job_id)
    if not old: raise HTTPException(404,"Job not found")
    source=await db.get(ContentSource,old.source_id) if old.source_id else None
    if not source or not source.enabled: raise HTTPException(409,"Source must exist and be enabled before retry")
    if old.status not in {"failed","partially_succeeded"}: raise HTTPException(409,"Only failed or partially succeeded jobs can be retried")
    new=IngestionJob(source_id=old.source_id,status="queued"); db.add(new); await db.commit(); await db.refresh(new)
    task=ingest_source.delay(old.source_id,new.id); new.celery_task_id=task.id; await db.commit()
    return {"job_id":new.id,"task_id":task.id,"status":"queued"}

@router.post("/api/v2/admin/imports/{iid}/reject")
async def reject_import(iid:int,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    x=await db.get(ImportedContent,iid)
    if not x: raise HTTPException(404,"Import not found")
    x.status="rejected"; await db.commit(); return {"status":"rejected"}

@router.get("/api/v2/public/imported-articles")
async def public_imported_articles(category:str|None=None,tag:str|None=None,limit:int=Query(20,ge=1,le=100),offset:int=Query(0,ge=0),db:AsyncSession=Depends(get_db)):
    q=select(ImportedContent).where(ImportedContent.status=="published")
    if category: q=q.where(ImportedContent.category==category)
    if tag: q=q.where(ImportedContent.tags.contains([tag]))
    total=(await db.scalar(select(func.count()).select_from(q.subquery()))) or 0
    rows=(await db.scalars(q.order_by(ImportedContent.created_at.desc()).offset(offset).limit(limit))).all()
    return {"articles":[{"id":x.id,"title":x.title,"excerpt":x.excerpt,"body":x.body,"category":x.category,"tags":x.tags,"author":x.author,"source_name":x.source_name,"source_url":x.canonical_url,"rights_info":x.rights_info,"published_at":x.published_at} for x in rows],"count":total}

# Advertiser and publisher self-service
@router.post("/api/v2/advertiser/profile")
async def advertiser_profile(data:dict,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_user)):
    obj=await db.scalar(select(Advertiser).where(Advertiser.user_id==u.id))
    if not obj: obj=Advertiser(user_id=u.id,company_name=str(data.get("company_name","Advertiser"))[:180]); db.add(obj)
    grant=await db.scalar(select(RoleGrant).where(RoleGrant.user_id==u.id,RoleGrant.role=="advertiser"))
    if not grant: db.add(RoleGrant(user_id=u.id,role="advertiser"))
    await db.commit(); await db.refresh(obj); return {"id":obj.id,"approved":obj.approved,"virtual_balance":str(obj.virtual_balance)}
@router.post("/api/v2/publisher/profile")
async def publisher_profile(data:PublisherIn,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_user)):
    obj=await db.scalar(select(Publisher).where(Publisher.user_id==u.id))
    if not obj: obj=Publisher(user_id=u.id,site_name=data.site_name,domain=data.domain.lower()); db.add(obj)
    grant=await db.scalar(select(RoleGrant).where(RoleGrant.user_id==u.id,RoleGrant.role=="publisher"))
    if not grant: db.add(RoleGrant(user_id=u.id,role="publisher"))
    await db.commit(); await db.refresh(obj); return {"id":obj.id,"approved":obj.approved}
@router.post("/api/v2/advertiser/campaigns")
async def create_campaign(data:CampaignIn,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_user)):
    a=await db.scalar(select(Advertiser).where(Advertiser.user_id==u.id))
    if not a: raise HTTPException(403,"Create advertiser profile first")
    if not a.approved: raise HTTPException(403,"Advertiser account awaits administrator approval")
    if data.pricing_model not in {"CPC","CPM"} or data.ends_at<=data.starts_at or data.daily_budget>data.total_budget: raise HTTPException(422,"Invalid campaign settings")
    if money(data.total_budget)<=0 or money(data.daily_budget)<=0 or money(data.unit_rate)<=0: raise HTTPException(422,"Budget and unit rate must be at least 0.0001 TEST")
    if data.starts_at.tzinfo is None or data.ends_at.tzinfo is None: raise HTTPException(422,"Campaign dates must include a timezone")
    c=Campaign(advertiser_id=a.id,**data.model_dump()); db.add(c); await db.commit(); await db.refresh(c); return {"id":c.id,"status":c.status}
@router.post("/api/v2/advertiser/campaigns/{cid}/creatives")
async def add_creative(cid:int,data:CreativeIn,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_user)):
    a=await db.scalar(select(Advertiser).where(Advertiser.user_id==u.id)); c=await db.get(Campaign,cid)
    if not a or not c or c.advertiser_id!=a.id: raise HTTPException(404,"Campaign not found")
    dest=urlparse(str(data.destination_url))
    if dest.scheme!="https": raise HTTPException(422,"Destination URL must use HTTPS")
    if data.image_url and urlparse(str(data.image_url)).scheme!="https": raise HTTPException(422,"Creative image URL must use HTTPS")
    cr=Creative(campaign_id=cid,**data.model_dump(mode="json")); db.add(cr); await db.commit(); await db.refresh(cr); return {"id":cr.id,"approved":False}
@router.post("/api/v2/publisher/placements")
async def add_placement(data:PlacementIn,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_user)):
    p=await db.scalar(select(Publisher).where(Publisher.user_id==u.id))
    if not p or not p.approved: raise HTTPException(403,"Approved publisher profile required")
    for origin in data.allowed_origins:
        parsed=urlparse(origin)
        host=(parsed.hostname or "").lower()
        if parsed.scheme not in ("http","https") or not parsed.netloc or not host or (host!=p.domain.lower() and not host.endswith("."+p.domain.lower())) or parsed.path not in ("","/"):
            raise HTTPException(422,"Every allowed origin must belong to the registered publisher domain")
    obj=Placement(publisher_id=p.id,public_id=secrets.token_urlsafe(24),**data.model_dump()); db.add(obj); await db.commit(); await db.refresh(obj); return {"placement_id":obj.public_id,"approved":False}

# Administrative approvals and virtual balance funding (fictional test currency only)
@router.get("/api/v2/admin/advertisers")
async def admin_advertisers(db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    rows=(await db.scalars(select(Advertiser).order_by(Advertiser.id.desc()))).all()
    return [{"id":x.id,"user_id":x.user_id,"company_name":x.company_name,"approved":x.approved,"virtual_balance":str(x.virtual_balance)} for x in rows]
@router.get("/api/v2/admin/publishers")
async def admin_publishers(db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    rows=(await db.scalars(select(Publisher).order_by(Publisher.id.desc()))).all()
    return [{"id":x.id,"user_id":x.user_id,"site_name":x.site_name,"domain":x.domain,"approved":x.approved} for x in rows]
@router.get("/api/v2/admin/campaigns")
async def admin_campaigns(db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    rows=(await db.scalars(select(Campaign).order_by(Campaign.id.desc()))).all()
    return [{"id":x.id,"advertiser_id":x.advertiser_id,"name":x.name,"status":x.status,"approved":x.approved,"spent":str(x.spent_total),"total_budget":str(x.total_budget)} for x in rows]
@router.get("/api/v2/admin/placements")
async def admin_placements(db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    rows=(await db.scalars(select(Placement).order_by(Placement.id.desc()))).all()
    return [{"id":x.id,"public_id":x.public_id,"publisher_id":x.publisher_id,"name":x.name,"origins":x.allowed_origins,"approved":x.approved,"active":x.active} for x in rows]
@router.get("/api/v2/admin/overview")
async def admin_overview(db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    total_impressions=(await db.scalar(select(func.count(AdEvent.id)).where(AdEvent.event_type=="impression",AdEvent.reported.is_(True)))) or 0
    total_clicks=(await db.scalar(select(func.count(AdEvent.id)).where(AdEvent.event_type=="click",AdEvent.reported.is_(True)))) or 0
    spend=(await db.scalar(select(func.coalesce(func.sum(AdEvent.charge),0)).where(AdEvent.billable.is_(True)))) or 0
    failed_jobs=(await db.scalar(select(func.count(IngestionJob.id)).where(IngestionJob.status=="failed"))) or 0
    invalid=(await db.scalar(select(func.count(InvalidAdEvent.id)))) or 0
    return {"impressions":total_impressions,"clicks":total_clicks,"ctr":round(total_clicks/total_impressions*100,2) if total_impressions else 0,"billable_spend":str(spend),"failed_jobs":failed_jobs,"invalid_events":invalid}

@router.post("/api/v2/admin/advertisers/{aid}/approve")
async def approve_advertiser(aid:int,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    x=await db.get(Advertiser,aid)
    if not x: raise HTTPException(404,"Not found")
    x.approved=True; await db.commit(); return {"approved":True}
@router.post("/api/v2/admin/publishers/{pid}/approve")
async def approve_publisher(pid:int,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    x=await db.get(Publisher,pid)
    if not x: raise HTTPException(404,"Not found")
    x.approved=True; await db.commit(); return {"approved":True}
@router.post("/api/v2/admin/campaigns/{cid}/approve")
async def approve_campaign(cid:int,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    x=await db.get(Campaign,cid)
    if not x: raise HTTPException(404,"Not found")
    x.approved=True; x.status="active"; await db.commit(); return {"approved":True}
@router.post("/api/v2/admin/creatives/{cid}/approve")
async def approve_creative(cid:int,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    x=await db.get(Creative,cid)
    if not x: raise HTTPException(404,"Not found")
    x.approved=True; await db.commit(); return {"approved":True}
@router.post("/api/v2/admin/creatives/{cid}/reject")
async def reject_creative(cid:int,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    x=await db.get(Creative,cid)
    if not x: raise HTTPException(404,"Not found")
    x.approved=False; await db.commit(); return {"approved":False}
@router.post("/api/v2/admin/placements/{pid}/approve")
async def approve_placement(pid:int,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    x=await db.get(Placement,pid)
    if not x: raise HTTPException(404,"Not found")
    x.approved=True; await db.commit(); return {"approved":True}
@router.post("/api/v2/admin/placements/{pid}/reject")
async def reject_placement(pid:int,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    x=await db.get(Placement,pid)
    if not x: raise HTTPException(404,"Not found")
    x.approved=False; x.active=False; await db.commit(); return {"approved":False}
@router.post("/api/v2/admin/advertisers/{aid}/test-credit")
async def credit_advertiser(aid:int,amount:Decimal=Query(gt=0,le=100000),db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    a=await db.get(Advertiser,aid)
    if not a: raise HTTPException(404,"Not found")
    a.virtual_balance=money(a.virtual_balance+amount); await db.commit(); return {"virtual_balance":str(a.virtual_balance),"currency":"TEST"}

@router.post("/api/v2/admin/users/{user_id}/roles/{role}")
async def grant_role(user_id:int,role:str,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    if role not in {"reader","advertiser","publisher","administrator"}: raise HTTPException(422,"Unsupported role")
    if not await db.get(User,user_id): raise HTTPException(404,"User not found")
    existing=await db.scalar(select(RoleGrant).where(RoleGrant.user_id==user_id,RoleGrant.role==role))
    if not existing: db.add(RoleGrant(user_id=user_id,role=role))
    if role=="administrator":
        user=await db.get(User,user_id); user.role="admin"
    await db.commit(); return {"user_id":user_id,"role":role,"granted":True}
@router.get("/api/v2/me/roles")
async def my_roles(db:AsyncSession=Depends(get_db),u:User=Depends(get_current_user)):
    grants=(await db.scalars(select(RoleGrant.role).where(RoleGrant.user_id==u.id))).all()
    return {"roles":sorted(set(grants+["reader"]+ (["administrator"] if u.role=="admin" else [])))}

# Public ad serving; origin is checked against exact configured origins
@router.get("/api/v2/sdk/ad/{public_id}")
async def get_ad(public_id:str,request:Request,category:str|None=None,tag:str|None=None,db:AsyncSession=Depends(get_db)):
    p=await db.scalar(select(Placement).where(Placement.public_id==public_id,Placement.active.is_(True),Placement.approved.is_(True)))
    if not p: return {"ad":None}
    publisher=await db.get(Publisher,p.publisher_id)
    if not publisher or not publisher.approved: return {"ad":None}
    origin=request.headers.get("origin","")
    if origin not in (p.allowed_origins or []): raise HTTPException(403,"Origin not registered for this placement")
    now=datetime.now(timezone.utc); day=now.date().isoformat()
    stmt=select(Campaign,Creative).join(Creative,Creative.campaign_id==Campaign.id).where(Campaign.approved.is_(True),Campaign.status=="active",Creative.approved.is_(True),Campaign.starts_at<=now,Campaign.ends_at>=now,Campaign.spent_total<Campaign.total_budget)
    rows=(await db.execute(stmt)).all()
    eligible=[]
    for c,cr in rows:
        daily_used = c.spent_today if c.budget_day == day else Decimal("0")
        if daily_used >= c.daily_budget: continue
        advertiser=await db.get(Advertiser,c.advertiser_id)
        if not advertiser or not advertiser.approved or advertiser.virtual_balance <= 0: continue
        if c.targets and c.targets.get("categories") and category not in c.targets["categories"]: continue
        if c.targets and c.targets.get("tags") and tag not in c.targets["tags"]: continue
        if f"{cr.width}x{cr.height}" not in (p.formats or []): continue
        eligible.append((c,cr))
    if not eligible: return {"ad":None}
    c,cr=secrets.choice(eligible) # documented equal-weight random selection among eligible campaign creatives
    impression_id=secrets.token_urlsafe(32); click_id=secrets.token_urlsafe(32)
    db.add_all([
        AdEvent(event_id=impression_id,event_type="impression",campaign_id=c.id,creative_id=cr.id,placement_id=p.id,publisher_id=p.publisher_id),
        AdEvent(event_id=click_id,event_type="click",campaign_id=c.id,creative_id=cr.id,placement_id=p.id,publisher_id=p.publisher_id),
    ])
    await db.commit()
    return {"ad":{"impression_event_id":impression_id,"click_event_id":click_id,"title":cr.title,"body":cr.body,"image_url":cr.image_url,"destination_url":cr.destination_url,"width":cr.width,"height":cr.height,"pricing_model":c.pricing_model},"placement_id":p.id,"publisher_id":p.publisher_id}

@router.post("/api/v2/sdk/events")
async def record_event(data:EventIn,request:Request,db:AsyncSession=Depends(get_db)):
    if data.event_type not in {"impression","click"}: raise HTTPException(422,"Invalid event type")
    ev=await db.scalar(select(AdEvent).where(AdEvent.event_id==data.event_id).with_for_update())
    if not ev or ev.event_type!=data.event_type:
        db.add(InvalidAdEvent(event_id=data.event_id[:128],reason="unknown_or_mismatched_token")); await db.commit()
        raise HTTPException(404,"Unknown event token")
    if ev.reported:
        db.add(InvalidAdEvent(event_id=data.event_id[:128],reason="duplicate_event")); await db.commit()
        raise HTTPException(409,"Duplicate event")
    if (datetime.now(timezone.utc)-ev.created_at).total_seconds()>3600:
        db.add(InvalidAdEvent(event_id=data.event_id[:128],reason="expired_event")); await db.commit()
        raise HTTPException(410,"Event token expired")
    placement=await db.get(Placement,ev.placement_id)
    if not placement or request.headers.get("origin","") not in (placement.allowed_origins or []):
        db.add(InvalidAdEvent(event_id=data.event_id[:128],reason="unregistered_origin")); await db.commit()
        raise HTTPException(403,"Origin not registered for this placement")
    # An impression is billable only when the SDK reports that it rendered the creative.
    # CPC charges only clicks; CPM charges impressions / 1000.
    c=await db.scalar(select(Campaign).where(Campaign.id==ev.campaign_id).with_for_update())
    a=await db.scalar(select(Advertiser).where(Advertiser.id==c.advertiser_id).with_for_update())
    amount=Decimal("0")
    billable=(data.event_type=="click" and c.pricing_model=="CPC") or (data.event_type=="impression" and c.pricing_model=="CPM")
    if billable:
        now=datetime.now(timezone.utc); today=now.date().isoformat()
        if c.budget_day!=today: c.budget_day=today; c.spent_today=Decimal("0")
        amount=event_charge(c.pricing_model,c.unit_rate,data.event_type)
        if c.spent_total+amount>c.total_budget or c.spent_today+amount>c.daily_budget or a.virtual_balance<amount:
            ev.reported=True; await db.commit(); raise HTTPException(409,"Campaign budget or virtual balance exhausted")
        c.spent_total=money(c.spent_total+amount); c.spent_today=money(c.spent_today+amount)
        a.virtual_balance=money(a.virtual_balance-amount)
        publisher_share,platform_share=split_revenue(amount)
        db.add(LedgerEntry(event_id=ev.event_id,campaign_id=c.id,advertiser_id=a.id,publisher_id=ev.publisher_id,charge=amount,publisher_revenue=publisher_share,platform_revenue=platform_share))
        ev.billable=True; ev.charge=amount
    ev.reported=True
    await db.commit()
    return {"accepted":True,"billable":billable,"charge":str(amount),"currency":"TEST"}

@router.get("/api/v2/advertiser/campaigns")
async def my_campaigns(db:AsyncSession=Depends(get_db),u:User=Depends(get_current_user)):
    a=await db.scalar(select(Advertiser).where(Advertiser.user_id==u.id))
    if not a: raise HTTPException(403,"Advertiser profile required")
    rows=(await db.scalars(select(Campaign).where(Campaign.advertiser_id==a.id).order_by(Campaign.id.desc()))).all()
    return [{"id":c.id,"name":c.name,"status":c.status,"approved":c.approved,"spent":str(c.spent_total),"budget":str(c.total_budget)} for c in rows]
@router.patch("/api/v2/advertiser/campaigns/{cid}/status")
async def set_campaign_status(cid:int,data:dict,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_user)):
    a=await db.scalar(select(Advertiser).where(Advertiser.user_id==u.id)); c=await db.get(Campaign,cid)
    if not a or not c or c.advertiser_id!=a.id: raise HTTPException(404,"Campaign not found")
    status_value=data.get("status")
    if status_value not in {"active","paused"}: raise HTTPException(422,"Status must be active or paused")
    if status_value=="active" and not c.approved: raise HTTPException(403,"Campaign is not approved")
    c.status=status_value; await db.commit(); return {"status":c.status}
@router.patch("/api/v2/admin/campaigns/{cid}/status")
async def admin_campaign_status(cid:int,data:dict,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_admin)):
    c=await db.get(Campaign,cid)
    if not c: raise HTTPException(404,"Campaign not found")
    value=data.get("status")
    if value not in {"active","paused","rejected"}: raise HTTPException(422,"Invalid campaign status")
    c.status=value
    if value=="rejected": c.approved=False
    await db.commit(); return {"status":c.status}

@router.get("/api/v2/analytics/summary")
async def analytics_summary(start_date:date|None=None,end_date:date|None=None,campaign_id:int|None=None,placement_id:int|None=None,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_user)):
    a=await db.scalar(select(Advertiser).where(Advertiser.user_id==u.id))
    p=await db.scalar(select(Publisher).where(Publisher.user_id==u.id))
    q=select(
        func.count(AdEvent.id).filter(and_(AdEvent.event_type=="impression",AdEvent.reported.is_(True))),
        func.count(AdEvent.id).filter(and_(AdEvent.event_type=="click",AdEvent.reported.is_(True))),
        func.coalesce(func.sum(case((AdEvent.billable.is_(True),AdEvent.charge),else_=0)),0),
    )
    if u.role!="admin":
        if a: q=q.where(AdEvent.campaign_id.in_(select(Campaign.id).where(Campaign.advertiser_id==a.id)))
        elif p: q=q.where(AdEvent.publisher_id==p.id)
        else: raise HTTPException(403,"No advertiser or publisher profile")
    if start_date: q=q.where(func.date(AdEvent.created_at)>=start_date)
    if end_date: q=q.where(func.date(AdEvent.created_at)<=end_date)
    if campaign_id: q=q.where(AdEvent.campaign_id==campaign_id)
    if placement_id: q=q.where(AdEvent.placement_id==placement_id)
    impressions,clicks,spend=(await db.execute(q)).one()
    invalid=(await db.scalar(select(func.count(InvalidAdEvent.id)))) or 0
    remaining=Decimal("0")
    publisher_revenue=Decimal("0")
    if a:
        budget_q=select(func.coalesce(func.sum(Campaign.total_budget-Campaign.spent_total),0)).where(Campaign.advertiser_id==a.id)
        if campaign_id: budget_q=budget_q.where(Campaign.id==campaign_id)
        remaining=(await db.scalar(budget_q)) or Decimal("0")
    if p:
        revenue_q=select(func.coalesce(func.sum(LedgerEntry.publisher_revenue),0)).where(LedgerEntry.publisher_id==p.id)
        if campaign_id: revenue_q=revenue_q.where(LedgerEntry.campaign_id==campaign_id)
        if placement_id: revenue_q=revenue_q.join(AdEvent,LedgerEntry.event_id==AdEvent.event_id).where(AdEvent.placement_id==placement_id)
        publisher_revenue=(await db.scalar(revenue_q)) or Decimal("0")
    if u.role=="admin":
        publisher_revenue=(await db.scalar(select(func.coalesce(func.sum(LedgerEntry.publisher_revenue),0)))) or Decimal("0")
    return {"impressions":impressions,"clicks":clicks,"ctr":round((clicks/impressions*100),2) if impressions else 0,
            "spend":str(spend if a or u.role=="admin" else 0),"remaining_budget":str(remaining),
            "publisher_revenue":str(publisher_revenue),"invalid_events":invalid,"currency":"TEST"}
@router.get("/api/v2/analytics/daily")
async def analytics_daily(start_date:date|None=None,end_date:date|None=None,campaign_id:int|None=None,placement_id:int|None=None,db:AsyncSession=Depends(get_db),u:User=Depends(get_current_user)):
    a=await db.scalar(select(Advertiser).where(Advertiser.user_id==u.id))
    p=await db.scalar(select(Publisher).where(Publisher.user_id==u.id))
    q=select(func.date(AdEvent.created_at).label("day"),func.count(AdEvent.id).filter(and_(AdEvent.event_type=="impression",AdEvent.reported.is_(True))).label("impressions"),func.count(AdEvent.id).filter(and_(AdEvent.event_type=="click",AdEvent.reported.is_(True))).label("clicks"),func.coalesce(func.sum(case((AdEvent.billable.is_(True),AdEvent.charge),else_=0)),0).label("charges"))
    if u.role!="admin":
        if a: q=q.where(AdEvent.campaign_id.in_(select(Campaign.id).where(Campaign.advertiser_id==a.id)))
        elif p:
            q=q.outerjoin(LedgerEntry,LedgerEntry.event_id==AdEvent.event_id).where(AdEvent.publisher_id==p.id)
            q=q.with_only_columns(func.date(AdEvent.created_at).label("day"),
                func.count(AdEvent.id).filter(and_(AdEvent.event_type=="impression",AdEvent.reported.is_(True))).label("impressions"),
                func.count(AdEvent.id).filter(and_(AdEvent.event_type=="click",AdEvent.reported.is_(True))).label("clicks"),
                func.coalesce(func.sum(LedgerEntry.publisher_revenue),0).label("charges"))
        else: raise HTTPException(403,"No advertiser or publisher profile")
    if start_date: q=q.where(func.date(AdEvent.created_at)>=start_date)
    if end_date: q=q.where(func.date(AdEvent.created_at)<=end_date)
    if campaign_id: q=q.where(AdEvent.campaign_id==campaign_id)
    if placement_id: q=q.where(AdEvent.placement_id==placement_id)
    q=q.group_by(func.date(AdEvent.created_at)).order_by(func.date(AdEvent.created_at))
    rows=(await db.execute(q)).all()
    return [{"date":str(r.day),"impressions":r.impressions,"clicks":r.clicks,"ctr":round((r.clicks/r.impressions*100),2) if r.impressions else 0,"charges":str(r.charges)} for r in rows]
