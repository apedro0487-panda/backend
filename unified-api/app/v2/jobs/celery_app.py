import os
from celery import Celery
redis_url=os.getenv("REDIS_URL","redis://redis:6379/0")
celery=Celery("blog_platform_v2",broker=redis_url,backend=redis_url,include=["app.v2.jobs.tasks"])
celery.conf.update(
    task_serializer="json", result_serializer="json", accept_content=["json"],
    timezone="UTC", enable_utc=True, task_acks_late=True,
    worker_prefetch_multiplier=1, task_reject_on_worker_lost=True,
    broker_transport_options={"visibility_timeout": 3600},
    beat_schedule={"v2-scan-enabled-sources":{"task":"app.v2.jobs.tasks.schedule_sources","schedule":60.0}},
)
