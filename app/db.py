import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Callable, TypeVar

from fastapi import HTTPException, Request, status
from psycopg import Connection, InterfaceError, OperationalError
from psycopg_pool import ConnectionPool


logger = logging.getLogger(__name__)
Result = TypeVar("Result")


def create_pool() -> ConnectionPool:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL must be configured")
    return ConnectionPool(
        conninfo=database_url,
        min_size=1,
        max_size=int(os.getenv("DATABASE_POOL_MAX_SIZE", "10")),
        check=ConnectionPool.check_connection,
        open=False,
        name="synq-ai-app",
    )


def get_pool(request: Request) -> ConnectionPool:
    pool: ConnectionPool | None = getattr(request.app.state, "pool", None)
    if pool is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database pool is not available",
        )
    return pool


@contextmanager
def transaction(pool: ConnectionPool) -> Iterator[Connection]:
    with pool.connection() as connection:
        with connection.transaction():
            yield connection


def retry_connection_operation(operation: Callable[[], Result]) -> Result:
    try:
        return operation()
    except (OperationalError, InterfaceError) as exc:
        logger.warning("Database connection failed; retrying operation (%s)", type(exc).__name__)
        return operation()
