"""FastAPI application entry point."""

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from .api import router
from .api_live import router as live_router
from .database import AdminSession, admin_engine, wait_for_database
from .demo_data import seed_demo_network
from .migrate import migrate
from .model_card import router as model_router

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    wait_for_database(admin_engine)
    migrate()
    with AdminSession() as session:
        seed_demo_network(session)
    yield


app = FastAPI(
    title="Reroute API",
    description="Live Warsaw transit: stop departures, line vehicles and delays.",
    version="0.1.0",
    lifespan=lifespan,
)

origins = [
    origin.strip() for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)
app.include_router(router)
app.include_router(live_router)
app.include_router(model_router)


# Statement timeout, lock wait, deadlock, serialisation failure, no free connection slot: the
# database is up but this request lost a race, so asking again in a few seconds should work.
BUSY_SQLSTATES = {"57014", "55P03", "40P01", "40001", "53300"}
BUSY = {"detail": "The database is busy, try again in a few seconds."}


@app.exception_handler(PoolTimeoutError)
def pool_exhausted(request: Request, error: Exception) -> JSONResponse:
    log.warning("%s %s: no free database connection: %s", request.method, request.url.path, error)
    return JSONResponse(BUSY, status_code=503, headers={"Retry-After": "5"})


@app.exception_handler(OperationalError)
def database_error(request: Request, error: Exception) -> JSONResponse:
    """A cancelled or blocked statement is "busy, retry"; a database that cannot be reached is
    reported as unavailable and logged with its traceback, since it will not fix itself."""
    orig = getattr(error, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None)
    where = f"{request.method} {request.url.path}"
    if sqlstate in BUSY_SQLSTATES:
        log.warning("%s: database busy (SQLSTATE %s): %s", where, sqlstate, orig)
        return JSONResponse(BUSY, status_code=503, headers={"Retry-After": "5"})
    log.error("%s: database unavailable (SQLSTATE %s)", where, sqlstate, exc_info=error)
    return JSONResponse(
        {"detail": "The database is unavailable right now."},
        status_code=503,
        headers={"Retry-After": "30"},
    )
