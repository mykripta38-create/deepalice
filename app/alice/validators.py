"""Проверка и разбор входящих запросов Яндекс Диалогов (без внешних зависимостей)."""
from typing import Any


def is_valid_request(body: Any, allowed_skill_id: str = "") -> bool:
    if not isinstance(body, dict):
        return False
    if not isinstance(body.get("version"), str):
        return False
    session = body.get("session")
    if not isinstance(session, dict) or not session.get("session_id"):
        return False
    if not isinstance(body.get("request"), dict):
        return False
    if allowed_skill_id and session.get("skill_id") != allowed_skill_id:
        return False
    return True


def get_utterance(body: dict) -> str:
    value = body["request"].get("original_utterance")
    return value.strip() if isinstance(value, str) else ""


def is_new_session(body: dict) -> bool:
    return bool(body["session"].get("new"))


def get_session_id(body: dict) -> str:
    return str(body["session"]["session_id"])


def is_ping(utterance: str) -> bool:
    """Яндекс при проверке навыка шлёт «ping»."""
    return utterance.lower() == "ping"


def get_device_key(body: dict) -> str:
    """Ключ устройства для хранения режима. Это НЕ доказательство личности говорящего."""
    session = body["session"]
    app_info = session.get("application")
    if isinstance(app_info, dict) and app_info.get("application_id"):
        return str(app_info["application_id"])
    return str(session.get("user_id") or session["session_id"])
