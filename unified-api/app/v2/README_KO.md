# V2 확장 패키지 (V1 기반 구현)

V2 도메인은 기존 unified FastAPI / PostgreSQL 기반에 additive로 연결되어 있습니다. V1의 `users`, `articles`, `comments`, `tags`, favorites/follows와 기존 Client/Admin API 계약은 유지합니다.

- `models.py`: V2 테이블 모델
- `router.py`: Source/Job/Publishing, Advertiser/Publisher, Campaign/Creative/Placement, SDK events, Analytics API
- `ingestion/service.py`: static HTML, Playwright dynamic HTML, RSS/Atom, REST JSON, URL/robots/SSRF 검사, 정규화/정제/중복 fingerprint
- `jobs/celery_app.py`, `jobs/tasks.py`: Redis broker, Celery worker/Beat, durable job status, retry/backoff, source schedule
- `advertising/accounting.py`: CPC/CPM charge rounding and 70/30 settlement
- `sdk/`: external JavaScript SDK and cross-origin demo site
- `fixtures/`: synthetic ingestion fixtures for all four source types

Alembic revision `0003_blog_platform_v2` creates V2 tables without modifying `0001` or `0002`. The migration is additive and the downgrade is deliberately non-destructive.

Runtime validation still required: Docker build, real PostgreSQL migration, worker recovery, external-origin browser tests, V1 regression tests, and all client acceptance scenarios. See `docs/REQUIREMENT_TRACEABILITY.md`.
