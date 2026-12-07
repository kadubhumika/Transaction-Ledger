# Importing config first: if anything is missing or invalid, the app stops here
# with a readable message. (The old code imported the database module before
# calling load_dotenv(), so DATABASE_URL from .env was read too late.)
from backend.config import settings

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from backend.database import SessionLocal
from backend.schema_check import check_schema_is_current
from backend.dependencies import authenticate_token
from backend.websocket_manager import manager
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

app = FastAPI()

def init_db():
    # The schema is managed by Alembic (`alembic upgrade head`), not create_all().
    # create_all() never alters existing tables, so it cannot apply changes such
    # as INTEGER -> NUMERIC(18,2). Fail fast if the migration has not been run.
    print("Checking database schema...")
    check_schema_is_current()
    print("Database schema is up to date! ")

@app.on_event("startup")
async def on_startup():
    loop = asyncio.get_event_loop()
    with ThreadPoolExecutor() as pool:
        await loop.run_in_executor(pool, init_db)
    await start_scheduler()
    print("🔥 Scheduler started!")
    print("Scheduler started successfully! ")

# Only your own frontend may call the API from a browser (CORS_ORIGINS in .env).
# The old allow_origins=["*"] + allow_credentials=True combination is invalid and
# unsafe. We authenticate with a Bearer header, not cookies, so no credentials.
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

WS_AUTH_TIMEOUT_SECONDS = 5


def _ws_user_email(token: str):
    """Blocking DB lookup; run in a thread. Returns the email or None."""
    db = SessionLocal()
    try:
        return authenticate_token(token, db).email
    except Exception:
        return None
    finally:
        db.close()


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """Browsers cannot send an Authorization header on a WebSocket, and putting
    the token in the URL leaks it into logs. So: connect, then the FIRST
    message must be {"type": "auth", "token": "<jwt>"} within 5 seconds."""
    await websocket.accept()

    email = None
    try:
        raw = await asyncio.wait_for(
            websocket.receive_text(), timeout=WS_AUTH_TIMEOUT_SECONDS
        )
        message = json.loads(raw)
        if message.get("type") == "auth" and isinstance(message.get("token"), str):
            email = await asyncio.get_event_loop().run_in_executor(
                None, _ws_user_email, message["token"]
            )
    except Exception:
        email = None

    if not email:
        await websocket.close(code=4401)      # 4401 = unauthorized
        return

    manager.register(email, websocket)
    await websocket.send_text(json.dumps({"type": "auth_ok"}))

    try:
        while True:
            await websocket.receive_text()    # we only push to clients; ignore input
    except Exception:
        pass
    finally:
        manager.disconnect(email, websocket)
