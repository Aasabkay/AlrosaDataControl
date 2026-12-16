#!/bin/sh
alembic upgrade head
python -m tools.seed_dictionaries
if [ "${DEMO_SEED:-0}" = "1" ]; then
    python -m tools.seed_demo_sources
fi
uvicorn app.main:app --host 0.0.0.0 --proxy-headers --forwarded-allow-ips="*"
