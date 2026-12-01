# Unified Conduit Backend

Client and Admin are served by **one FastAPI process**, use **one async SQLAlchemy engine/session factory**, and share **one PostgreSQL database**.

## API surfaces retained

- Client: `/api/...` (RealWorld/Conduit endpoints)
- Admin: `/api/v1/admin/...` (existing Admin frontend endpoints)
- Health: `/health`
- OpenAPI: `/docs`

The Admin API retains its existing `/api/v1/admin/posts` URL even though the records are stored in the Client `articles` table.

## Docker Compose

The sibling `backend/my-small-api/docker-compose.yml` now builds this directory as the only API service. From that directory:

```powershell
Copy-Item .env.example .env   # if not already present; set strong values
# Ensure POSTGRES_PASSWORD, SECRET_KEY, ADMIN_EMAIL, ADMIN_PASSWORD are set in .env
docker compose up -d --build
```

Services:

- `db`: PostgreSQL database `realworld`
- `api`: one unified FastAPI backend on host port `8000`
- `client-web`: Client frontend on `5173`, proxies `/api` to `api:8000`
- `admin-web`: Admin frontend on `5174`, calls `http://localhost:8000`

## Database migration and backup

The single Alembic history normalizes both original schemas:

- `users.name` -> `users.username`
- `posts` -> `articles`
- `articles.content` / `comments.content` -> `body`
- `comments.post_id` -> `comments.article_id`
- adds Client/Admin metadata and association tables where missing

The migration is designed to be additive/non-destructive and does not drop existing rows. **Back up the PostgreSQL volume before the first rollout.** Do not run `docker compose down -v`; that deletes the database volume.

## Authentication

Both Client and Admin tokens use the same `SECRET_KEY`. Client accepts its existing `Token` authorization scheme; Admin accepts `Bearer` (and the shared dependency also accepts `Token`). Admin endpoints separately enforce `users.role = 'admin'` and active account status.

## Important

The old backend directories are retained in the project only as source backups. Compose no longer builds or starts either old backend. Do not start the old `my-small-api` or `admin-panel-integration/backend` containers alongside this unified service.
