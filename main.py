
from contextlib import asynccontextmanager
import asyncio
import json
import logging

from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware

from backend.config import settings
from backend.database import SessionLocal
from backend.schema_check import check_schema_is_current
from backend.dependencies import authenticate_token
from backend.websocket_manager import manager
from backend.websocket_pubsub import redis_websocket_listener

from backend.bank_account_routes import router as bank_router
from backend.routes import auth_router
from backend.transaction_routes import router as txn_router
from backend.search_routes import router as search_router
from backend.profile_routes import router as profile_router
from backend.analytics_routes import router as analytics_router
from backend.pdf_routes import router as pdf_router
from backend.scheduled_routes import router as scheduled_router
from backend.scheduler_engine import start_scheduler
from backend.recurring_routes import router as recurring_router
from backend.beneficiary_routes import router as beneficiary_router
from backend.scheduler_engine import start_scheduler, stop_scheduler
import logging
from backend.logging_config import configure_logging

configure_logging(settings.LOG_LEVEL)

log = logging.getLogger("ledger.websocket")

WS_AUTH_TIMEOUT_SECONDS = 5


def init_db():
    """Fail fast if the database schema is not current."""
    log.info("Checking database schema")
    check_schema_is_current()
    log.info("Database schema is up to date")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(init_db)
    await start_scheduler()

    listener_task = asyncio.create_task(
        redis_websocket_listener(manager),
        name="redis-websocket-listener",
    )

    log.info("Scheduler and Redis WebSocket listener started")

    try:
        yield
    finally:
        listener_task.cancel()

        try:
            await listener_task
        except asyncio.CancelledError:
            pass

        stop_scheduler()

        log.info("Application shutdown complete")


app = FastAPI(lifespan=lifespan)

ALLOWED_ORIGINS = settings.cors_origins_list

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(scheduled_router)
app.include_router(txn_router)
app.include_router(search_router)
app.include_router(profile_router)
app.include_router(analytics_router)
app.include_router(pdf_router)
app.include_router(bank_router)
app.include_router(recurring_router)
app.include_router(beneficiary_router)


def _ws_user_email(token: str):
    """Validate JWT and return its owner's email."""
    db = SessionLocal()

    try:
        return authenticate_token(token, db).email
    except Exception:
        return None
    finally:
        db.close()


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """Authenticate using the first WebSocket message."""

    await websocket.accept()
    email = None

    try:
        raw = await asyncio.wait_for(
            websocket.receive_text(),
            timeout=WS_AUTH_TIMEOUT_SECONDS,
        )

        message = json.loads(raw)

        if (
            isinstance(message, dict)
            and message.get("type") == "auth"
            and isinstance(message.get("token"), str)
        ):
            email = await asyncio.to_thread(
                _ws_user_email,
                message["token"],
            )

    except Exception:
        email = None

    if not email:
        await websocket.close(code=4401)
        return

    manager.register(email, websocket)
    await websocket.send_text(json.dumps({"type": "auth_ok"}))

    try:
        while True:
            await websocket.receive_text()
    except Exception:
        pass
    finally:
        manager.disconnect(email, websocket)
