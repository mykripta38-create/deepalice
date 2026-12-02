"""Формирование ответа Алисе. Формат совпадает с прежним main.py."""
import re

ALICE_TEXT_LIMIT = 1000  # у Диалогов лимит 1024, оставляем запас


def clean_for_voice(text: str) -> str:
    """Убирает markdown и лишние пробелы: ответ будет озвучен."""
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    text = re.sub(r"[*_`#>|]+", "", text)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.MULTILINE)
    return re.sub(r"\s+", " ", text).strip()


def truncate(text: str, limit: int = ALICE_TEXT_LIMIT) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    # режем по границе предложения, иначе по пробелу
    for sep in (". ", "! ", "? "):
        pos = cut.rfind(sep)
        if pos > limit // 2:
            return cut[: pos + 1]
    return cut.rsplit(" ", 1)[0] + "..."


def build_response(body: dict, text: str, end_session: bool = False) -> dict:
    return {
        "version": body["version"],
        "session": body["session"],
        "response": {
            "text": truncate(clean_for_voice(text)) or "Не расслышала вас.",
            "end_session": end_session,
        },
    }
