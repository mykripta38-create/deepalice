"""Подключение к PostgreSQL, миграции и фоновая инициализация."""
import asyncio
import logging
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from app.database.repository import Repository
from app.profiles.modes import DEFAULT_MEMBERS

logger = logging.getLogger(__name__)
MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


def normalize_url(url: str) -> str:
    """postgres://... и postgresql://... -> драйвер psycopg 3."""
    for prefix in ("postgresql+psycopg://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def make_engine(url: str) -> AsyncEngine:
    return create_async_engine(
        url,
        pool_size=3,
        max_overflow=2,
        pool_pre_ping=True,   # Neon усыпляет вычисления, старые соединения закрываются
        pool_recycle=300,
        connect_args={"connect_timeout": 15, "prepare_threshold": None},  # совместимо с pooler
    )


def run_migrations(url: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, "head")


class Storage:
    """Держатель БД. repo появляется, когда миграции применены (в фоне после старта)."""

    def __init__(self) -> None:
        self.repo: Repository | None = None
        self.engine: AsyncEngine | None = None
        self.state = "off"  # off / starting / ready / failed


async def init_storage(settings, storage: Storage, profiles) -> None:
    if not settings.database_url:
        return
    storage.state = "starting"
    url = normalize_url(settings.database_url)
    storage.engine = make_engine(url)
    for attempt in range(1, 6):
        try:
            await asyncio.to_thread(run_migrations, url)
            repo = Repository(async_sessionmaker(storage.engine, expire_on_commit=False))
            profiles.set_members(await repo.ensure_members(DEFAULT_MEMBERS))
            await repo.purge_old_messages(settings.history_retention_days)
            storage.repo = repo
            storage.state = "ready"
            logger.info("PostgreSQL готов")
            return
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Инициализация БД, попытка %d из 5", attempt)
            await asyncio.sleep(5 * attempt)
    storage.state = "failed"
    logger.error("БД недоступна: работаем без памяти и истории")
