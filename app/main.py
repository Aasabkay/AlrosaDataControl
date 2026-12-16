import logging
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routers import main_router
from app.config import validate_config
from app.database.repositories.reconciliations import fail_stale_runs
from app.database.session import SessionLocal, engine

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_config()
    async with SessionLocal() as session:
        failed = await fail_stale_runs(session)
        if failed:
            await session.commit()
            logger.warning("Помечено как failed незавершённых сверок: %s", failed)
    yield
    await engine.dispose()

app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health")
async def health():
    return {"status": "ok"}


app.include_router(main_router)

if __name__ == '__main__':
    uvicorn.run('app.main:app', reload=True)
