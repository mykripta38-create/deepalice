"""Логика одного хода диалога.

Лимит Яндекс Диалогов на ответ ~3 с, а DeepSeek бывает медленнее. Поэтому:
- ждём модель не дольше reply_budget секунд;
- если не успели, запрос продолжает работать в фоне, Алисе уходит
  «думаю, скажите "ответ"», а готовый ответ отдаётся на следующей реплике.
Колонка сама не заговорит — только после реплики пользователя.
"""
import asyncio
import logging
import time

from app.alice.validators import (
    get_session_id,
    get_utterance,
    is_ping,
)
from app.core.errors import AIError
from app.core.settings import Settings

logger = logging.getLogger(__name__)

GREETING = "Привет! Я подключена к DeepSeek. Спросите меня о чём-нибудь."
FALLBACK_THINKING = "Дольше обычного думаю над ответом. Скажите «ответ» через пару секунд."
STILL_THINKING = "Ещё думаю. Скажите «ответ» ещё раз через пару секунд."
AI_FAILED = "Извините, не получилось получить ответ. Повторите вопрос, пожалуйста."
NOT_CONFIGURED = "Ассистент пока не настроен. Проверьте ключ DeepSeek."

PENDING_PHRASES = {
    "ответ", "готово", "ну", "ну что", "ну как", "что там", "есть ответ",
    "давай ответ", "скажи ответ", "где ответ", "скажи", "ответь",
}
PENDING_TTL = 120.0
PENDING_MAX = 100


def _norm(text: str) -> str:
    return text.lower().strip(" .,!?«»\"'")


class Orchestrator:
    def __init__(self, ai, settings: Settings, clock=time.monotonic):
        self.ai = ai
        self.settings = settings
        self._clock = clock
        # session_id -> (asyncio.Task, created_at)
        self._pending: dict[str, tuple[asyncio.Task, float]] = {}

    def _purge(self) -> None:
        now = self._clock()
        for key in [k for k, (_, t) in self._pending.items() if now - t > PENDING_TTL]:
            self._pending.pop(key, None)
        while len(self._pending) > PENDING_MAX:
            self._pending.pop(next(iter(self._pending)), None)

    @staticmethod
    def _swallow(task: asyncio.Task) -> None:
        # чтобы брошенная задача не сыпала «exception was never retrieved»
        if not task.cancelled():
            task.exception()

    async def handle(self, body: dict) -> tuple[str, bool]:
        """Возвращает (текст ответа, end_session)."""
        started = self._clock()
        utterance = get_utterance(body)
        session_id = get_session_id(body)
        self._purge()

        if is_ping(utterance):
            return "pong", False
        if not utterance:
            return GREETING, False

        # пользователь просит готовый ответ на прошлый вопрос
        if session_id in self._pending and _norm(utterance) in PENDING_PHRASES:
            task, _ = self._pending[session_id]
            if not task.done():
                return STILL_THINKING, False
            self._pending.pop(session_id)
            return self._result(task), False

        # новый вопрос: старый отложенный ответ больше не нужен
        self._pending.pop(session_id, None)

        if not self.settings.deepseek_api_key:
            return NOT_CONFIGURED, False

        task = asyncio.ensure_future(self.ai.ask(utterance))
        task.add_done_callback(self._swallow)
        try:
            answer = await asyncio.wait_for(
                asyncio.shield(task), timeout=self.settings.reply_budget
            )
        except asyncio.TimeoutError:
            self._pending[session_id] = (task, self._clock())
            logger.warning("DeepSeek не уложился в %.1f с, ответ отложен", self.settings.reply_budget)
            return FALLBACK_THINKING, False
        except AIError as exc:
            logger.error("Ошибка ИИ: %s", exc)
            return AI_FAILED, False
        except Exception:  # noqa: BLE001 — вебхук не должен падать
            logger.exception("Непредвиденная ошибка при обращении к ИИ")
            return AI_FAILED, False

        logger.info("ответ за %.2f с, %d символов", self._clock() - started, len(answer))
        return answer, False

    @staticmethod
    def _result(task: asyncio.Task) -> str:
        try:
            return task.result()
        except AIError as exc:
            logger.error("Ошибка ИИ в фоне: %s", exc)
        except Exception:  # noqa: BLE001
            logger.exception("Непредвиденная ошибка в фоновой задаче")
        return AI_FAILED
