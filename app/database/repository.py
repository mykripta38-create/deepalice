"""Доступ к PostgreSQL. Возвращает простые словари, а не ORM-объекты."""
import asyncio
import hashlib
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.database.models import Conversation, FamilyMember, Memory, Message


def profile_archive_session_id(session_id: str, device_key: str, member_id: int | None) -> str:
    """Стабильный внутренний ключ архива для конкретной сессии и профиля.

    В Яндекс Диалогах session_id общий для всех, кто говорит с одной колонкой.
    Поэтому нельзя использовать его как единственный ключ Conversation:
    после переключения профиля сообщения иначе попадут в архив первого профиля.
    Хеш фиксированной длины сохраняет ограничение колонки String(100), не раскрывая
    исходные идентификаторы в ключе БД. Старые строки архива остаются нетронутыми.
    """
    identity = f"{device_key}\x00{session_id}\x00{member_id if member_id is not None else 'none'}"
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _member_dict(m: FamilyMember) -> dict:
    return {"id": m.id, "slot": m.slot, "name": m.name, "role": m.role, "settings": dict(m.settings or {})}


class Repository:
    def __init__(self, sessionmaker: async_sessionmaker):
        self._sm = sessionmaker
        self._save_lock = asyncio.Lock()

    async def ping(self) -> None:
        async with self._sm() as s:
            await s.execute(text("SELECT 1"))

    # --- участники ---
    async def ensure_members(self, defaults: list[tuple[str, str, str]]) -> list[dict]:
        async with self._sm() as s, s.begin():
            existing = {m.slot for m in (await s.scalars(select(FamilyMember))).all()}
            for slot, name, role in defaults:
                if slot not in existing:
                    s.add(FamilyMember(slot=slot, name=name, role=role, settings={}))
        return await self.list_members()

    async def list_members(self) -> list[dict]:
        async with self._sm() as s:
            rows = (await s.scalars(select(FamilyMember).order_by(FamilyMember.id))).all()
            return [_member_dict(m) for m in rows]

    async def is_memory_disabled(self, member_id: int, scope: str) -> bool:
        async with self._sm() as s:
            m = await s.get(FamilyMember, member_id)
            return bool(m) and scope in (m.settings or {}).get("memory_disabled", [])

    async def set_memory_disabled(self, member_id: int, scope: str, disabled: bool) -> None:
        async with self._sm() as s, s.begin():
            m = await s.get(FamilyMember, member_id)
            if m is None:
                return
            settings = dict(m.settings or {})
            current = set(settings.get("memory_disabled", []))
            (current.add if disabled else current.discard)(scope)
            settings["memory_disabled"] = sorted(current)
            m.settings = settings  # новое значение, чтобы SQLAlchemy заметил изменение

    # --- долговременная память ---
    @staticmethod
    def _owner(q, member_id: int | None):
        return q.where(Memory.member_id.is_(None) if member_id is None else Memory.member_id == member_id)

    async def add_memory(self, scope: str, member_id: int | None, text_: str, text_norm: str) -> bool:
        """False, если такой факт уже есть (проверка на дубли)."""
        async with self._sm() as s, s.begin():
            q = self._owner(select(Memory.id).where(Memory.scope == scope, Memory.text_norm == text_norm), member_id)
            if (await s.scalar(q.limit(1))) is not None:
                return False
            s.add(Memory(scope=scope, member_id=member_id, text=text_, text_norm=text_norm))
            return True

    async def list_memories(self, scope: str, member_id: int | None, limit: int = 15) -> list[str]:
        async with self._sm() as s:
            q = self._owner(select(Memory.text).where(Memory.scope == scope), member_id)
            return list((await s.scalars(q.order_by(Memory.id.desc()).limit(limit))).all())

    async def delete_memories(self, scope: str, member_id: int | None, needle_norm: str) -> int:
        async with self._sm() as s, s.begin():
            q = self._owner(
                select(Memory.id).where(Memory.scope == scope, Memory.text_norm.contains(needle_norm, autoescape=True)),
                member_id,
            )
            ids = list((await s.scalars(q)).all())
            if ids:
                await s.execute(delete(Memory).where(Memory.id.in_(ids)))
            return len(ids)

    async def find_memories(self, scope: str, member_id: int | None, needle_norm: str, limit: int = 30) -> list[dict]:
        async with self._sm() as s:
            q = self._owner(
                select(Memory.id, Memory.text, Memory.text_norm).where(
                    Memory.scope == scope,
                    Memory.text_norm.contains(needle_norm, autoescape=True),
                ),
                member_id,
            )
            rows = (await s.execute(q.order_by(Memory.id.desc()).limit(limit))).all()
            return [{"id": row[0], "text": row[1], "text_norm": row[2]} for row in rows]

    async def delete_memory_ids(self, scope: str, member_id: int | None, memory_ids: list[int]) -> int:
        if not memory_ids:
            return 0
        async with self._sm() as s, s.begin():
            q = self._owner(delete(Memory).where(Memory.scope == scope, Memory.id.in_(memory_ids)), member_id)
            result = await s.execute(q)
            return result.rowcount or 0

    # --- история ---
    async def save_turn(self, session_id: str, device_key: str, member_id: int | None, user_text: str, assistant_text: str) -> None:
        archive_key = profile_archive_session_id(session_id, device_key, member_id)
        async with self._save_lock:
            async with self._sm() as s, s.begin():
                conv = await s.scalar(select(Conversation).where(Conversation.session_id == archive_key))
                if conv is None:
                    conv = Conversation(session_id=archive_key, device_key=device_key, member_id=member_id)
                    s.add(conv)
                    await s.flush()
                else:
                    conv.last_at = datetime.now(timezone.utc)
                    # Защитная проверка: одна и та же запись архива не может
                    # незаметно сменить владельца профиля.
                    if conv.member_id != member_id:
                        raise RuntimeError("Archive conversation profile mismatch")
                s.add(Message(conversation_id=conv.id, role="user", content=user_text))
                s.add(Message(conversation_id=conv.id, role="assistant", content=assistant_text))

    async def purge_old_messages(self, days: int) -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        async with self._sm() as s, s.begin():
            await s.execute(delete(Message).where(Message.created_at < cutoff))
            await s.execute(delete(Conversation).where(Conversation.last_at < cutoff))
