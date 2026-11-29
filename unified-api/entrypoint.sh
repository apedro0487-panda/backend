#!/bin/sh
set -eu

# Apply the single shared schema migration before serving either API surface.
alembic upgrade head
python -m scripts.seed_admin
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
