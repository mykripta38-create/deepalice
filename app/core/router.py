"""Разбор голосовых команд (без ИИ): режимы и память. Чистые функции."""
from dataclasses import dataclass

from app.core.text import norm

FAMILY_PREFIXES = ("для семьи", "про семью", "в семье", "в семейную память", "семейное")
STATUS_PHRASES = {
    "какой режим", "какой сейчас режим", "какой режим включен", "кто сейчас говорит",
    "кто сейчас",
}
MEMORY_KINDS = {"remember", "list", "forget", "toggle"}


@dataclass
class Intent:
    kind: str  # switch, exit, status, remember, list, forget, toggle
    target: str = ""  # для switch: slot
    scope: str = "personal"  # personal / family
    text: str = ""
    enabled: bool = True


def _adult_slot(tokens: list[str]) -> str:
    if any(t in ("2", "два", "второй", "вторая", "второго") for t in tokens):
        return "adult2"
    return "adult1"


def _child_slot(tokens: list[str]) -> str:
    """Без уточнения сохраняем совместимость: детский режим = профиль ребёнка 1."""
    if any(t in ("2", "два", "второй", "вторая", "второго", "вторую", "вторым") for t in tokens):
        return "child2"
    return "child1"


def parse_intent(raw: str) -> Intent | None:
    t = norm(raw)
    if not t:
        return None
    tokens = t.split()

    # --- режимы ---
    if t in STATUS_PHRASES:
        return Intent("status")
    if len(tokens) <= 6:
        if "взросл" in t and any(w in t for w in ("выключи", "выйди", "выход", "закрой", "отключи")):
            return Intent("exit")
        if "режим" in t or t in ("я ребенок", "я гость", "я взрослый"):
            if "взросл" in t:
                return Intent("switch", target=_adult_slot(tokens))
            if "детск" in t or "ребен" in t:
                return Intent("switch", target=_child_slot(tokens))
            if "гост" in t:
                return Intent("switch", target="guest")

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
