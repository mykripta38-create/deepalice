"""Разбор голосовых команд (без ИИ): режимы и память. Чистые функции."""
from dataclasses import dataclass

from app.core.text import norm

FAMILY_PREFIXES = ("для семьи", "про семью", "в семье", "в семейную память", "семейное")
MEMORY_KINDS = {"remember", "list", "forget", "toggle"}
_STATUS_FORMS = {
    ("какой", "режим"),
    ("какой", "сейчас", "режим"),
    ("какой", "режим", "сейчас"),
    ("какой", "режим", "включен"),
    ("какой", "режим", "включен", "сейчас"),
    ("какой", "сейчас", "включен", "режим"),
    ("какой", "профиль"),
    ("какой", "профиль", "сейчас"),
    ("какой", "сейчас", "профиль"),
    ("какой", "детский", "профиль"),
    ("кто", "сейчас"),
    ("кто", "сейчас", "говорит"),
    ("в", "каком", "режиме", "я", "сейчас"),
}
_STATUS_FILLERS = {"алиса", "скажи", "подскажи", "пожалуйста", "мне", "а"}


@dataclass
class Intent:
    kind: str  # switch, exit, status, remember, list, forget, toggle
    target: str = ""  # для switch: slot
    scope: str = "personal"  # personal / family
    text: str = ""
    enabled: bool = True


def _is_status_request(tokens: list[str]) -> bool:
    # Голосовой распознаватель иногда добавляет обращение и вежливые слова.
    words = list(tokens)
    while words and words[0] in _STATUS_FILLERS:
        words.pop(0)
    while words and words[-1] in _STATUS_FILLERS:
        words.pop()
    return tuple(words) in _STATUS_FORMS


def _adult_slot(tokens: list[str]) -> str:
    if any(t in ("2", "два", "второй", "вторая", "второго") for t in tokens):
        return "adult2"
    return "adult1"


def _child_slot(tokens: list[str]) -> str | None:
    """Возвращает профиль только при явном имени или номере ребёнка."""
    if any(t in ("саша", "саши", "сашу", "сашей") for t in tokens):
        return "child2"
    if any(t in ("2", "два", "второй", "вторая", "второго", "вторую", "вторым") for t in tokens):
        return "child2"
    if any(t in ("вика", "вики", "вику", "первый", "первая", "первого", "первую", "первым", "1", "один", "одна") for t in tokens):
        return "child1"
    return None


def parse_intent(raw: str) -> Intent | None:
    t = norm(raw)
    if not t:
        return None
    tokens = t.split()

    # --- режимы ---
    if _is_status_request(tokens):
        return Intent("status")
    if len(tokens) <= 8:
        if "взросл" in t and any(w in t for w in ("выключи", "выйди", "выход", "закрой", "отключи")):
            return Intent("exit")

        switch_words = {"включи", "включить", "переключи", "переключить", "выбери", "активируй"}
        has_switch_verb = any(word in tokens for word in switch_words)
        has_child_name = any(word in tokens for word in ("вика", "вики", "вику", "саша", "саши", "сашу", "сашей"))
        has_child_marker = any(
            word.startswith("ребен") or word in ("детский", "детского", "детскому", "детским", "детском")
            for word in tokens
        )
        starts_profile_command = tokens[0] in ("режим", "детский")

        # Совместимость со старыми короткими голосовыми командами.
        if t == "я взрослый":
            return Intent("switch", target="adult1")
        if t == "я гость":
            return Intent("switch", target="guest")

        if "взросл" in t and ("режим" in t or has_switch_verb):
            return Intent("switch", target=_adult_slot(tokens))
        if has_child_marker or has_child_name:
            if has_switch_verb or starts_profile_command or t in ("я ребенок", "я вика", "я саша"):
                return Intent("switch", target=_child_slot(tokens) or "child_unspecified")
        if "режим" in t and "гост" in t:
            return Intent("switch", target="guest")
        if t in ("я ребенок", "я вика"):
            return Intent("switch", target="child1")
        if t == "я саша":
            return Intent("switch", target="child2")

    # --- память ---
    if tokens[0] == "запомни":
        rest = raw.strip()[len("запомни"):].lstrip(" ,:;-")
        scope = "personal"
        low = rest.lower()
        for prefix in FAMILY_PREFIXES:
            if low.startswith(prefix):
                scope = "family"
                rest = rest[len(prefix):].lstrip(" ,:;-")
                break
        if rest.lower().startswith("что "):
            rest = rest[4:]
        return Intent("remember", scope=scope, text=rest.strip(" ."))
    if t.startswith(("что ты помнишь", "что ты знаешь обо мне", "что ты знаешь про меня")):
        return Intent("list", scope="family" if "семь" in t else "personal")
    if tokens[0] == "забудь":
        return Intent("forget", text=raw.strip()[len("забудь"):].strip(" ,.:;-"))
    if t.startswith(("не запоминай", "запоминай")) and ("семейн" in t or "личн" in t):
        return Intent(
            "toggle",
            scope="family" if "семейн" in t else "personal",
            enabled=not t.startswith("не "),
        )
    return None
