"""Логика одного хода диалога.

Порядок: ping/приветствие -> отложенный ответ -> режимы и PIN -> команды памяти -> ИИ.
Права проверяются здесь и в сервисах, а не промптом.

Лимит Яндекс Диалогов ~3 с, поэтому reply_budget считается от начала хода
(вместе с чтением памяти). Если модель не успела, она дорабатывает в фоне,
а Алиса просит сказать «ответ». Колонка сама не заговорит.
"""
import asyncio
import logging
import time
from dataclasses import dataclass

from app.alice.validators import (
    get_device_key,
    get_session_id,
    get_utterance,
    is_new_session,
    is_ping,
)
from app.core.context import build_messages
from app.core.errors import AIError
from app.core.router import MEMORY_KINDS, parse_intent
from app.core.settings import Settings

logger = logging.getLogger(__name__)

GREETING = "Привет! Я подключена к DeepSeek. Спросите меня о чём-нибудь."
FALLBACK_THINKING = "Дольше обычного думаю над ответом. Скажите «ответ» через пару секунд."
STILL_THINKING = "Ещё думаю. Скажите «ответ» ещё раз через пару секунд."
AI_FAILED = "Извините, не получилось получить ответ. Повторите вопрос, пожалуйста."
NOT_CONFIGURED = "Ассистент пока не настроен. Проверьте ключ DeepSeek."
STALE_ANSWER = "Режим изменился, поэтому прежний ответ недоступен. Задайте вопрос ещё раз."


@dataclass
class Pending:
    task: asyncio.Task
    created: float
    device_key: str
    slot: str
    epoch: int

PENDING_PHRASES = {
    "ответ", "готово", "ну", "ну что", "ну как", "что там", "есть ответ",
    "давай ответ", "скажи ответ", "где ответ", "скажи", "ответь",
}
PENDING_TTL = 120.0
PENDING_MAX = 100
PURGE_INTERVAL = 24 * 3600


def _norm(text: str) -> str:
    return text.lower().strip(" .,!?«»\"'")


class Orchestrator:
    def __init__(self, ai, settings: Settings, profiles, memory, history, storage, clock=time.monotonic):
        self.ai, self.settings = ai, settings
        self.profiles, self.memory, self.history, self.storage = profiles, memory, history, storage
        self._clock = clock
        self._pending: dict[tuple[str, str], Pending] = {}
        self._bg: set[asyncio.Future] = set()
        self._last_purge = clock()

    # --- служебное ---
    def _purge(self) -> None:
        now = self._clock()
        for key in [k for k, p in self._pending.items() if now - p.created > PENDING_TTL]:
            self._pending.pop(key, None)
        while len(self._pending) > PENDING_MAX:
            self._pending.pop(next(iter(self._pending)), None)

    def _spawn(self, coro) -> None:
        task = asyncio.ensure_future(coro)
        self._bg.add(task)
        task.add_done_callback(self._bg_done)

    def _bg_done(self, task: asyncio.Future) -> None:
        self._bg.discard(task)
        if not task.cancelled() and task.exception():
            logger.error("Фоновая задача: %r", task.exception())

    @staticmethod
    def _swallow(task: asyncio.Task) -> None:
        if not task.cancelled():
            task.exception()

    # --- основной ход ---
    async def handle(self, body: dict) -> tuple[str, bool]:
        started = self._clock()
        utterance = get_utterance(body)
        session_id = get_session_id(body)
        device_key = get_device_key(body)
        self._purge()

        if is_new_session(body) or not utterance:
            self._spawn(self.memory.warm())  # будим БД заранее
        if is_ping(utterance):
            return "pong", False
        if not utterance:
            return GREETING, False

        pkey = (device_key, session_id)
        if pkey in self._pending and _norm(utterance) in PENDING_PHRASES:
            pend = self._pending[pkey]
            if not self._authorized(pend, device_key):
                self._pending.pop(pkey, None)
                return STALE_ANSWER, False
            if not pend.task.done():
                return STILL_THINKING, False
            self._pending.pop(pkey, None)
            return self._result(pend.task), False

        # режимы и PIN (эти реплики никуда не сохраняются)
        intent = parse_intent(utterance)
        reply = self.profiles.handle(device_key, utterance, intent)
        if reply is not None:
            self._pending.pop(pkey, None)  # ответ из другого режима не отдаём
            return reply, False

        member = self.profiles.current(device_key)
        epoch = self.profiles.epoch(device_key)
        confirmation_context = (device_key, session_id, member.slot, epoch)
        confirmation_reply = await self.memory.confirm_pending(member, utterance, confirmation_context)
        if confirmation_reply is not None:
            return confirmation_reply, False

        if intent is not None and intent.kind in MEMORY_KINDS:
            reply = await self.memory.execute(member, intent, confirmation_context=confirmation_context)
            if intent.kind == "list" and not self.profiles.is_valid(device_key, member.slot, epoch):
                return STALE_ANSWER, False
            return reply, False

        self._pending.pop(pkey, None)
        if not self.settings.deepseek_api_key:
            return NOT_CONFIGURED, False

        memory_lines = await self.memory.context_for(member)
        # Профиль мог измениться, пока БД читала личную/семейную память.
        # Не отправляем устаревший приватный контекст во внешний API.
        if not self.profiles.is_valid(device_key, member.slot, epoch):
            return STALE_ANSWER, False
        hist_key = f"{session_id}:{member.slot}"  # история не перетекает между профилями
        messages = build_messages(
            self.settings, member.role, memory_lines, self.history.get(hist_key), utterance
        )
        task = asyncio.ensure_future(
            self._answer(session_id, device_key, hist_key, member, utterance, messages, epoch)
        )
        task.add_done_callback(self._swallow)
        remaining = max(0.3, self.settings.reply_budget - (self._clock() - started))
        try:
            answer = await asyncio.wait_for(asyncio.shield(task), timeout=remaining)
        except asyncio.TimeoutError:
            pend = Pending(task, self._clock(), device_key, member.slot, epoch)
            self._pending[pkey] = pend
            logger.warning("DeepSeek не уложился в бюджет %.1f с, ответ отложен", self.settings.reply_budget)
            return FALLBACK_THINKING, False
        except AIError as exc:
            logger.error("Ошибка ИИ: %s", exc)
            return AI_FAILED, False
        except Exception:  # noqa: BLE001 — вебхук не должен падать
            logger.exception("Непредвиденная ошибка при обращении к ИИ")
            return AI_FAILED, False

        if not self.profiles.is_valid(device_key, member.slot, epoch):
            return STALE_ANSWER, False
        logger.info("ответ за %.2f с, роль=%s, %d символов", self._clock() - started, member.role, len(answer))
        return answer, False

    async def _answer(self, session_id, device_key, hist_key, member, utterance, messages, epoch) -> str:
        answer = await self.ai.ask(messages)
        if not self.profiles.is_valid(device_key, member.slot, epoch):
            return STALE_ANSWER
        self.history.add(hist_key, utterance, answer)
        self._spawn(self._record(session_id, device_key, member.id, utterance, answer))
        return answer

    def _authorized(self, pend: Pending, device_key: str) -> bool:
        if pend.device_key != device_key:
            return False
        self.profiles.current(device_key)
        return self.profiles.is_valid(device_key, pend.slot, pend.epoch)

    async def _record(self, session_id, device_key, member_id, user_text, answer) -> None:
        repo = self.storage.repo
        if repo is None:
            return
        await repo.save_turn(session_id, device_key, member_id, user_text, answer)
        if self._clock() - self._last_purge > PURGE_INTERVAL:
            self._last_purge = self._clock()
            await repo.purge_old_messages(self.settings.history_retention_days)

    @staticmethod
    def _result(task: asyncio.Task) -> str:
        try:
            return task.result()
        except AIError as exc:
            logger.error("Ошибка ИИ в фоне: %s", exc)
        except Exception:  # noqa: BLE001
            logger.exception("Непредвиденная ошибка в фоновой задаче")
        return AI_FAILED
