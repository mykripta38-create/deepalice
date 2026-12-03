"""Точка входа FastAPI."""
import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.alice.webhook import router as alice_router
from app.core.ai_client import DeepSeekClient
from app.core.orchestrator import Orchestrator
from app.core.settings import load_settings
from app.database.session import Storage, init_storage
from app.memory.long_term import MemoryService
from app.memory.short_term import History
from app.profiles.users import ProfileManager

settings = load_settings()
logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)
storage = Storage()


@asynccontextmanager
async def lifespan(app: FastAPI):
    ai = DeepSeekClient(settings)
    profiles = ProfileManager(settings)
    memory = MemoryService(storage, settings)
    history = History(turns=settings.history_turns)
    app.state.settings = settings
    app.state.orchestrator = Orchestrator(ai, settings, profiles, memory, history, storage)

    if not settings.deepseek_api_key:
        logger.error("DEEPSEEK_API_KEY не задан — ответы ИИ работать не будут")
    if not settings.database_url:
        logger.warning("DATABASE_URL не задан — память и история отключены")
    if not settings.adult_pin:
        logger.warning("ADULT_PIN не задан — взрослые режимы недоступны")
    logger.info("Запуск: модель=%s", settings.deepseek_model)

    # БД поднимаем в фоне: сервис отвечает Алисе сразу, даже если Neon ещё просыпается
    init_task = asyncio.create_task(init_storage(settings, storage, profiles))
    yield
    init_task.cancel()
    if storage.engine is not None:
        await storage.engine.dispose()
    await ai.aclose()


app = FastAPI(title="Home AI Core", lifespan=lifespan)
app.include_router(alice_router)


# GET/HEAD на «/» и /health — для аптайм-робота и health-check Render.
@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
async def root():
    return {"status": "ok"}


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "ai_configured": bool(settings.deepseek_api_key),
        "db": storage.state,
    }
