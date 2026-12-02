"""Настройки из переменных окружения. Секреты в коде не хранятся."""
import os
from dataclasses import dataclass

DEFAULT_SYSTEM_PROMPT = (
    "Ты голосовой ассистент на Яндекс Станции. Отвечай по-русски, очень кратко: "
    "не более 3-4 предложений. Твой ответ будет озвучен, поэтому не используй "
    "списки, markdown, эмодзи и специальное форматирование."
)


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    deepseek_api_key: str
    deepseek_base_url: str
    deepseek_model: str
    deepseek_thinking: str  # "disabled" / "enabled" / "" (не отправлять параметр)
    max_tokens: int
    temperature: float
    ai_timeout: float  # сколько ждём DeepSeek в фоне, сек
    reply_budget: float  # сколько ждём до ответа Алисе, сек (лимит Диалогов ~3 с)
    allowed_skill_id: str  # если задан, принимаем запросы только этого навыка
    log_level: str
    system_prompt: str


def load_settings() -> Settings:
    return Settings(
        deepseek_api_key=os.environ.get("DEEPSEEK_API_KEY", ""),
        deepseek_base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/"),
        deepseek_model=os.environ.get("DEEPSEEK_MODEL", "deepseek-flash"),
        deepseek_thinking=os.environ.get("DEEPSEEK_THINKING", "disabled"),
        max_tokens=_int("MAX_TOKENS", 300),
        temperature=_float("TEMPERATURE", 0.7),
        ai_timeout=_float("AI_TIMEOUT_SECONDS", 25.0),
        reply_budget=_float("REPLY_BUDGET_SECONDS", 2.4),
        allowed_skill_id=os.environ.get("ALLOWED_SKILL_ID", ""),
        log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        system_prompt=os.environ.get("SYSTEM_PROMPT", DEFAULT_SYSTEM_PROMPT),
    )
