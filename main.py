"""Точка входа FastAPI."""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.alice.webhook import router as alice_router
from app.core.ai_client import DeepSeekClient
from app.core.orchestrator import Orchestrator
from app.core.settings import load_settings

settings = load_settings()
logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    ai = DeepSeekClient(settings)
    app.state.settings = settings
    app.state.orchestrator = Orchestrator(ai, settings)
    if not settings.deepseek_api_key:
        logger.error("DEEPSEEK_API_KEY не задан — ответы ИИ работать не будут")
    logger.info("Запуск: модель=%s", settings.deepseek_model)
    yield
    await ai.aclose()


app = FastAPI(title="Home AI Core", lifespan=lifespan)
app.include_router(alice_router)


# GET/HEAD на «/» и /health — для аптайм-робота и health-check Render.
@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
async def root():
    return {"status": "ok"}


@app.get("/health")
async def health():
    return {"status": "ok", "ai_configured": bool(settings.deepseek_api_key)}
