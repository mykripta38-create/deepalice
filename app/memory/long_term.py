"""Долговременная память (личная и семейная) поверх PostgreSQL.

Сохраняется только то, что человек явно попросил запомнить. Каждое сообщение
автоматически в память не попадает.
"""
import asyncio
import logging
import time
from dataclasses import dataclass

from app.core.router import Intent
from app.core.settings import Settings
from app.core.text import looks_secret, norm
from app.profiles.modes import Member, can

logger = logging.getLogger(__name__)

OP_TIMEOUT = 2.0
CACHE_TTL = 120.0
MAX_TEXT = 300
FORGET_CONFIRM_TTL = 60.0

@dataclass
class PendingForget:
    created: float
    records: list[tuple[str, int | None, int, str]]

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
        self._cache_epoch: dict[str, int] = {}
        self._pending_forget: dict[tuple, PendingForget] = {}

    def _invalidate_cache(self, slot: str | None = None) -> None:
        keys = {slot} if slot is not None else set(self._cache) | set(self._loading)
        for key in keys:
            self._cache.pop(key, None)
            self._cache_epoch[key] = self._cache_epoch.get(key, 0) + 1
            self._loading.pop(key, None)

    # --- контекст для модели (критический путь: короткий таймаут) ---
    async def context_for(self, member: Member) -> list[str]:
        repo = self.storage.repo
        if repo is None or not (can(member.role, "memory.personal.read") or can(member.role, "memory.family.read")):
            return []
        key = member.slot
        generation = self._cache_epoch.get(key, 0)
        hit = self._cache.get(key)
        if hit and self._clock() - hit[0] < CACHE_TTL:
            logger.debug("memory_context_cache_hit slot=%s", member.slot)
            return hit[1]
        logger.debug("memory_context_cache_miss slot=%s", member.slot)
        task = self._loading.get(key)
        if task is None:
            generation = self._cache_epoch.get(key, 0)
            task = asyncio.ensure_future(self._load(repo, member, key, generation))
            self._loading[key] = task
            task.add_done_callback(lambda t, k=key: self._loaded(k, t))
        try:
            result = await asyncio.wait_for(asyncio.shield(task), self.settings.context_timeout)
            if generation != self._cache_epoch.get(key, 0):
                return await self.context_for(member)
            return result
        except asyncio.TimeoutError:
            logger.warning("memory_context_timeout slot=%s cached_fallback=%s", member.slot, bool(hit))
            if generation != self._cache_epoch.get(key, 0):
                return await self.context_for(member)
            return hit[1] if hit else []  # БД просыпается: отвечаем без памяти, кэш прогреется
        except Exception:
            if generation != self._cache_epoch.get(key, 0):
                return await self.context_for(member)
            return hit[1] if hit else []

    def _loaded(self, key: str, task: asyncio.Future) -> None:
        if self._loading.get(key) is task:
            self._loading.pop(key, None)
        if not task.cancelled() and task.exception():
            logger.error("Не удалось загрузить память: %r", task.exception())

    async def _load(self, repo, member: Member, key: str, generation: int) -> list[str]:
        started = self._clock()
        lines: list[str] = []
        total_limit = max(0, min(int(self.settings.memory_limit), 15))
        personal_limit = min(8, total_limit)
        family_limit = min(7, max(0, total_limit - personal_limit))
        disabled = set((member.settings or {}).get("memory_disabled", []))
        if can(member.role, "memory.personal.read") and member.id is not None and "personal" not in disabled:
            lines += await repo.list_memories("personal", member.id, personal_limit)
        if can(member.role, "memory.family.read") and "family" not in disabled and family_limit:
            lines += [f"(семья) {t}" for t in await repo.list_memories("family", None, family_limit)]
        if self._cache_epoch.get(key, 0) == generation:
            self._cache[key] = (self._clock(), lines)
        logger.info("memory_context_loaded slot=%s personal=%d family=%d elapsed_ms=%d",
                    member.slot, sum(not x.startswith("(семья) ") for x in lines),
                    sum(x.startswith("(семья) ") for x in lines),
                    int((self._clock() - started) * 1000))
        return lines

    async def warm(self) -> None:
        """Будим базу заранее, пока человек ещё не задал вопрос."""
        repo = self.storage.repo
        if repo is not None:
            await repo.ping()

    # --- команды памяти ---
    async def execute(self, member: Member, intent: Intent, confirmation_context: tuple | None = None) -> str:
        repo = self.storage.repo
        if repo is None:
            return M_NOT_READY
        task = asyncio.ensure_future(self._dispatch(repo, member, intent, confirmation_context))
        task.add_done_callback(lambda t: None if t.cancelled() else t.exception())
        try:
            return await asyncio.wait_for(asyncio.shield(task), self.op_timeout)
        except asyncio.TimeoutError:
            return M_SLOW
        except Exception:
            logger.exception("Ошибка команды памяти")
            return M_ERROR

    async def _dispatch(self, repo, member: Member, intent: Intent, confirmation_context: tuple | None = None) -> str:
        if intent.kind == "remember":
            return await self._remember(repo, member, intent)
        if intent.kind == "list":
            return await self._list(repo, member, intent)
        if intent.kind == "forget":
            return await self._forget(repo, member, intent, confirmation_context)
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
        self._invalidate_cache()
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

    async def _forget(self, repo, member: Member, intent: Intent, confirmation_context: tuple | None) -> str:
        needle = norm(intent.text)
        if len(needle) < 3:
            return "Скажите, что именно забыть."
        scopes = []
        if can(member.role, "memory.personal.write") and member.id is not None:
            scopes.append(("personal", member.id))
        if can(member.role, "memory.family.write"):
            scopes.append(("family", None))
        candidates = []
        for scope, owner in scopes:
            for row in await repo.find_memories(scope, owner, needle, 30):
                candidates.append((scope, owner, row["id"], row["text"], row["text_norm"]))
        if not candidates:
            return "Ничего подходящего не нашла."
        exact = [r for r in candidates if r[4] == needle]
        if len(exact) == 1 and len(candidates) == 1:
            scope, owner, memory_id, _, _ = exact[0]
            removed = await repo.delete_memory_ids(scope, owner, [memory_id])
            self._invalidate_cache()
            return f"Забыла записей: {removed}."
        if confirmation_context is None:
            return "Нашла несколько похожих записей. Повторите команду из активного профиля, чтобы подтвердить удаление."
        records = [(scope, owner, memory_id, text_) for scope, owner, memory_id, text_, _ in candidates[:4]]
        self._pending_forget[confirmation_context] = PendingForget(self._clock(), records)
        preview = "; ".join(f"{'семейная' if s == 'family' else 'личная'}: {t}" for s, _, _, t in records)
        more = f" Нашла всего {len(candidates)}; показываю первые {len(records)} и удалю только показанные." if len(candidates) > 4 else ""
        return f"Нашла {len(candidates)} записей: {preview}.{more} Удалить именно показанные? Скажите «да» или «нет» в течение минуты."

    async def confirm_pending(self, member: Member, raw: str, confirmation_context: tuple) -> str | None:
        pending = self._pending_forget.get(confirmation_context)
        if pending is None:
            return None
        if self._clock() - pending.created > FORGET_CONFIRM_TTL:
            self._pending_forget.pop(confirmation_context, None)
            return "Время подтверждения истекло. Повторите команду, если нужно."
        answer = norm(raw)
        if answer in {"нет", "не надо", "отмена", "отмени", "стоп"}:
            self._pending_forget.pop(confirmation_context, None)
            return "Хорошо, ничего не удалила."
        if answer not in {"да", "подтверждаю", "удаляй", "да удали"}:
            self._pending_forget.pop(confirmation_context, None)
            return None
        self._pending_forget.pop(confirmation_context, None)
        removed = 0
        repo = self.storage.repo
        if repo is None:
            return M_NOT_READY
        for scope, owner, memory_id, _ in pending.records:
            removed += await repo.delete_memory_ids(scope, owner, [memory_id])
        self._invalidate_cache()
        return f"Подтверждено. Забыла записей: {removed}."

    async def _toggle(self, repo, member: Member, intent: Intent) -> str:
        if not can(member.role, "memory.settings") or member.id is None:
            return "Менять настройки памяти могут только взрослые."
        await repo.set_memory_disabled(member.id, intent.scope, not intent.enabled)
        settings = dict(member.settings or {})
        disabled = set(settings.get("memory_disabled", []))
        (disabled.discard if intent.enabled else disabled.add)(intent.scope)
        settings["memory_disabled"] = sorted(disabled)
        member.settings = settings
        self._invalidate_cache(member.slot)
        what = "семейных" if intent.scope == "family" else "личных"
        return f"Запоминание {what} данных {'включено' if intent.enabled else 'выключено'}."
