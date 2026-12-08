"""Долговременная память (личная и семейная) поверх PostgreSQL.

Сохраняется только то, что человек явно попросил запомнить. Каждое сообщение
автоматически в память не попадает.
"""
import asyncio
import logging
import time

from app.core.router import Intent
from app.core.settings import Settings
from app.core.text import looks_secret, norm
from app.profiles.modes import Member, can

logger = logging.getLogger(__name__)

OP_TIMEOUT = 2.0
CACHE_TTL = 120.0
MAX_TEXT = 300

M_NOT_READY = "Память ещё запускается. Попробуйте через минуту."
M_SLOW = "База данных просыпается. Повторите команду через несколько секунд."
M_ERROR = "Не получилось обратиться к памяти. Попробуйте ещё раз."


class DBSlow(Exception):
    pass


class MemoryService:
    def __init__(self, storage, settings: Settings, clock=time.monotonic, op_timeout: float = OP_TIMEOUT):
        self.storage, self.settings, self._clock, self.op_timeout = storage, settings, clock, op_timeout
        self._cache: dict[str, tuple[float, list[str]]] = {}
        self._loading: dict[str, asyncio.Future] = {}

    # --- контекст для модели (критический путь: короткий таймаут) ---
    async def context_for(self, member: Member) -> list[str]:
        repo = self.storage.repo
        if repo is None or not (can(member.role, "memory.personal.read") or can(member.role, "memory.family.read")):
            return []
        key = member.slot
        hit = self._cache.get(key)
        if hit and self._clock() - hit[0] < CACHE_TTL:
            return hit[1]
        task = self._loading.get(key)
        if task is None:
            task = asyncio.ensure_future(self._load(repo, member))
            self._loading[key] = task
            task.add_done_callback(lambda t, k=key: self._loaded(k, t))
        try:
            return await asyncio.wait_for(asyncio.shield(task), self.settings.context_timeout)
        except asyncio.TimeoutError:
            return hit[1] if hit else []  # БД просыпается: отвечаем без памяти, кэш прогреется
        except Exception:
            return hit[1] if hit else []

    def _loaded(self, key: str, task: asyncio.Future) -> None:
        self._loading.pop(key, None)
        if not task.cancelled() and task.exception():
            logger.error("Не удалось загрузить память: %r", task.exception())

    async def _load(self, repo, member: Member) -> list[str]:
        lines: list[str] = []
        limit = self.settings.memory_limit
        if can(member.role, "memory.personal.read") and member.id is not None:
            lines += await repo.list_memories("personal", member.id, limit)
        if can(member.role, "memory.family.read"):
            lines += [f"(семья) {t}" for t in await repo.list_memories("family", None, limit)]
        lines = lines[:limit]
        self._cache[member.slot] = (self._clock(), lines)
        return lines

    async def warm(self) -> None:
        """Будим базу заранее, пока человек ещё не задал вопрос."""
        repo = self.storage.repo
        if repo is not None:
            await repo.ping()

    # --- команды памяти ---
    async def execute(self, member: Member, intent: Intent) -> str:
        repo = self.storage.repo
        if repo is None:
            return M_NOT_READY
        task = asyncio.ensure_future(self._dispatch(repo, member, intent))
        task.add_done_callback(lambda t: None if t.cancelled() else t.exception())
        try:
            return await asyncio.wait_for(asyncio.shield(task), self.op_timeout)
        except asyncio.TimeoutError:
            return M_SLOW
        except Exception:
            logger.exception("Ошибка команды памяти")
            return M_ERROR

    async def _dispatch(self, repo, member: Member, intent: Intent) -> str:
        if intent.kind == "remember":
            return await self._remember(repo, member, intent)
        if intent.kind == "list":
            return await self._list(repo, member, intent)
        if intent.kind == "forget":
            return await self._forget(repo, member, intent)
        if intent.kind == "toggle":
            return await self._toggle(repo, member, intent)
        return M_ERROR

    async def _remember(self, repo, member: Member, intent: Intent) -> str:
        scope, text = intent.scope, intent.text
        if not text:
            return "Что именно запомнить?"
        if not can(member.role, f"memory.{scope}.write"):
            return "Гостю запоминать нельзя." if member.role == "guest" else "Семейную память меняют только взрослые."
        if looks_secret(text):
            return "Такое я не запоминаю: пароли, ключи и номера хранить небезопасно."
        if len(text) > MAX_TEXT:
            return "Слишком длинно. Скажите короче."
        owner = member.id if scope == "personal" else None
        if scope == "personal" and owner is None:
            return M_NOT_READY
        if member.id is not None and await repo.is_memory_disabled(member.id, scope):
            return "Запоминание этой категории выключено."
        added = await repo.add_memory(scope, owner, text, norm(text))
        self._cache.clear()
        if added:
            return "Запомнила для всей семьи." if scope == "family" else "Запомнила в личную память."
        return "Я это уже помню."

    async def _list(self, repo, member: Member, intent: Intent) -> str:
        scope = intent.scope
        if scope == "all":
            can_personal = can(member.role, "memory.personal.read") and member.id is not None
            can_family = can(member.role, "memory.family.read")
            if not can_personal and not can_family:
                return "В гостевом режиме память недоступна."

            personal = (
                await repo.list_memories("personal", member.id, 6)
                if can_personal else []
            )
            family = (
                await repo.list_memories("family", None, 6)
                if can_family else []
            )
            if not personal and not family:
                return "Пока ничего не помню."

            sections = []
            if personal:
                shown = personal[:5]
                tail = " и другие записи" if len(personal) > 5 else ""
                sections.append("о тебе: " + "; ".join(t.rstrip(".") for t in shown) + tail)
            if family:
                shown = family[:5]
                tail = " и другие записи" if len(family) > 5 else ""
                sections.append("о семье: " + "; ".join(t.rstrip(".") for t in shown) + tail)
            return "Я помню: " + ". ".join(sections) + "."

        if not can(member.role, f"memory.{scope}.read"):
            return "В этом режиме личной памяти нет."
        owner = member.id if scope == "personal" else None
        if scope == "personal" and owner is None:
            return M_NOT_READY
        items = await repo.list_memories(scope, owner, 6)
        if not items:
            return "Пока ничего не помню."
        shown = items[:5]
        tail = " Есть и другие записи." if len(items) > 5 else ""
        return "Я помню: " + "; ".join(t.rstrip(".") for t in shown) + "." + tail

    async def _forget(self, repo, member: Member, intent: Intent) -> str:
        needle = norm(intent.text)
        if len(needle) < 3:
            return "Скажите, что именно забыть."
        removed = 0
        if can(member.role, "memory.personal.write") and member.id is not None:
            removed += await repo.delete_memories("personal", member.id, needle)
        if can(member.role, "memory.family.write"):
            removed += await repo.delete_memories("family", None, needle)
        self._cache.clear()
        return f"Забыла записей: {removed}." if removed else "Ничего подходящего не нашла."

    async def _toggle(self, repo, member: Member, intent: Intent) -> str:
        if not can(member.role, "memory.settings") or member.id is None:
            return "Менять настройки памяти могут только взрослые."
        await repo.set_memory_disabled(member.id, intent.scope, not intent.enabled)
        what = "семейных" if intent.scope == "family" else "личных"
        return f"Запоминание {what} данных {'включено' if intent.enabled else 'выключено'}."
