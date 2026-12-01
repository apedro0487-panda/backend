from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app import models

from app.routers import articles, auth, comments, profiles, tags
from app.routers.admin import auth as admin_auth
from app.routers.admin import comments as admin_comments
from app.routers.admin import dashboard as admin_dashboard
from app.routers.admin import posts as admin_posts
from app.routers.admin import users as admin_users

from app.v2.router import router as v2_router
from app.database import engine

app = FastAPI(
    title="Conduit Unified API",
    description="Unified Client, Admin, and V2 Platform API.",
    version="2.0.0",
)

origins = settings.cors_origins_list

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# V1 Client API
for router in (
    auth.router,
    auth.canonical_router,
    articles.router,
    tags.router,
    comments.router,
    profiles.router,
):
    app.include_router(router, prefix="/api")

# V1 Admin API
for router in (
    admin_auth.router,
    admin_users.router,
    admin_posts.router,
    admin_comments.router,
    admin_dashboard.router,
):
    app.include_router(router)

# V2 Platform API
app.include_router(v2_router)

@app.get("/health", tags=["Health"])
async def health():
    return {
        "status": "ok",
        "service": "unified-api",
        "version": "2.0.0",
    }

@app.on_event("shutdown")
async def shutdown() -> None:
    await engine.dispose()
