from contextlib import asynccontextmanager
import logging
from typing import AsyncIterator

from fastapi import Depends, FastAPI, HTTPException
from psycopg import Error as PsycopgError
from psycopg_pool import ConnectionPool, PoolTimeout
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.auth import Identity, get_identity, load_identities, require_role
from app.db import create_pool, get_pool
from app.models import AnswerRequest, AnswerResponse, EventRequest
from app.service import answer_question, ingest_event


logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.identities = load_identities(require_all=True)
    database_pool = create_pool()
    try:
        database_pool.open()
        database_pool.wait()
        app.state.pool = database_pool
        yield
    finally:
        app.state.pool = None
        database_pool.close()


app = FastAPI(title="Synq AI FDE Service", lifespan=lifespan)


@app.exception_handler(PsycopgError)
@app.exception_handler(PoolTimeout)
async def handle_database_error(request: Request, exc: Exception) -> JSONResponse:
    logger.error("Database request failed (%s)", type(exc).__name__)
    return JSONResponse(
        status_code=503,
        content={"detail": "Database temporarily unavailable"},
    )


@app.get("/health")
def health(pool: ConnectionPool = Depends(get_pool)) -> dict[str, str]:
    try:
        with pool.connection() as connection:
            connection.execute("SELECT 1")
    except (PsycopgError, PoolTimeout) as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable") from exc
    return {"status": "ok"}


@app.post("/events")
def post_event(
    event: EventRequest,
    identity: Identity = Depends(get_identity),
    pool: ConnectionPool = Depends(get_pool),
) -> dict[str, str]:
    require_role(identity, "feed")
    return ingest_event(pool, identity.company_id, event)


@app.post("/answers", response_model=AnswerResponse)
def post_answer(
    request: AnswerRequest,
    identity: Identity = Depends(get_identity),
    pool: ConnectionPool = Depends(get_pool),
) -> dict[str, object]:
    require_role(identity, "operations", "finance")
    return answer_question(pool, identity.company_id, identity.role, request)
