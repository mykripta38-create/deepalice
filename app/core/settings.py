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
    database_url: str = ""
    history_retention_days: int = 30
    adult_pin: str = ""  # PIN для взрослых режимов; пусто = взрослые режимы выключены
    default_role: str = "guest"  # guest или child
    adult_unlock_minutes: int = 30
    context_timeout: float = 0.6  # сколько ждём память из БД до ответа, сек
    memory_limit: int = 15
    history_turns: int = 6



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
        database_url=os.environ.get("DATABASE_URL", ""),
        history_retention_days=_int("HISTORY_RETENTION_DAYS", 30),
        adult_pin=os.environ.get("ADULT_PIN", ""),
        default_role=os.environ.get("DEFAULT_ROLE", "guest").lower()
        if os.environ.get("DEFAULT_ROLE", "guest").lower() in ("guest", "child")
        else "guest",
        adult_unlock_minutes=_int("ADULT_UNLOCK_MINUTES", 30),
        context_timeout=_float("CONTEXT_TIMEOUT_SECONDS", 0.6),
        memory_limit=_int("MEMORY_LIMIT", 15),
        history_turns=_int("HISTORY_TURNS", 6),
    )
