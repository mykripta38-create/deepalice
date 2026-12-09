"""Разбор голосовых команд (без ИИ): режимы и память. Чистые функции."""
import re
from dataclasses import dataclass

from app.core.text import norm

FAMILY_PREFIXES = (
    "для всей семьи",
    "и для всей семьи",
    "для семейной памяти",
    "для нашей семьи",
    "на всю семью",
    "для семьи",
    "про семью",
    "в семье",
    "в семейную память",
    "семейное",
)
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
# Разделители после «запомни» / семейного префикса (включая тире и кавычки).
_LEAD_STRIP = " \t\r\n,.:;!?\u2014\u2013\u2212-«»\"'()[]"
_REMEMBER_HEAD = re.compile(
    r"^[\s«»\"']*(?:(?:алиса|пожалуйста)\s*[,!:.—-]*\s*)*(?:запомни|запиши|сохрани|добавь(?:\s+в\s+память)?)(?![а-яё])[\s«»\"']*",
    flags=re.IGNORECASE,
)


@dataclass
class Intent:
    kind: str  # switch, exit, status, remember, list, forget, toggle
    target: str = ""  # для switch: slot
    scope: str = "personal"  # personal / family / all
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


def _strip_lead(text: str) -> str:
    return text.lstrip(_LEAD_STRIP)


def _parse_remember(raw: str, tokens: list[str]) -> Intent:
    """Разбор «запомни»: устойчив к кавычкам, тире и регистру; текст факта без lower()."""
    m = _REMEMBER_HEAD.match(raw)
    if m:
        rest = raw[m.end():]
    else:
        rest = " ".join(tokens[1:])
    rest = _strip_lead(rest)
    scope = "personal"
    low = rest.lower().replace("ё", "е")
    # Естественный порядок слов: «запиши в память для всей семьи».
    # Общий указатель «в память» не должен скрывать следующий семейный префикс.
    if low.startswith("в память"):
        rest = _strip_lead(rest[len("в память"):])
        low = rest.lower().replace("ё", "е")
    for prefix in FAMILY_PREFIXES:
        if low.startswith(prefix):
            scope = "family"
            rest = _strip_lead(rest[len(prefix):])
            low = rest.lower().replace("ё", "е")
            break
    if low.startswith("что "):
        rest = rest[4:]
    return Intent("remember", scope=scope, text=rest.strip(" ."))


def parse_intent(raw: str) -> Intent | None:
    t = norm(raw)
    if not t:
        return None
    tokens = t.split()

    # Память раньше режимов: «запомни … Саша … включить» не должно переключать профиль.
    if _REMEMBER_HEAD.match(raw):
        return _parse_remember(raw, tokens)
    if t.startswith(("что ты помнишь", "что ты знаешь обо мне", "что ты знаешь про меня")):
        if "семь" in t:
            scope = "family"
        elif "обо мне" in t or "про меня" in t:
            scope = "personal"
        else:
            scope = "all"
        return Intent("list", scope=scope)
    if tokens[0] == "забудь":
        return Intent("forget", text=_strip_lead(" ".join(tokens[1:])).strip(" ."))
    if t.startswith(("не запоминай", "запоминай")) and ("семейн" in t or "личн" in t):
        return Intent(
            "toggle",
            scope="family" if "семейн" in t else "personal",
            enabled=not t.startswith("не "),
        )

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
        # «включи мультики для Саши» — не переключение профиля.
        # Нужны «режим»/«профиль», явное «на Имя» или короткая команда с одним именем.
        profile_context = "режим" in t or "профиль" in t
        name_forms = ("вика", "вики", "вику", "саша", "саши", "сашу", "сашей")
        explicit_retarget = any(
            i > 0 and tokens[i - 1] == "на" and tokens[i] in name_forms
            for i in range(len(tokens))
        )
        short_name_switch = (
            len(tokens) == 2 and tokens[0] in switch_words and tokens[1] in name_forms
        )

        # Совместимость со старыми короткими голосовыми командами.
        if t == "я взрослый":
            return Intent("switch", target="adult1")
        if t == "я гость":
            return Intent("switch", target="guest")

        if "взросл" in t and ("режим" in t or has_switch_verb):
            return Intent("switch", target=_adult_slot(tokens))
        if has_child_marker or has_child_name:
            if starts_profile_command or t in ("я ребенок", "я вика", "я саша"):
                return Intent("switch", target=_child_slot(tokens) or "child_unspecified")
            if has_switch_verb and (profile_context or explicit_retarget or short_name_switch):
                return Intent("switch", target=_child_slot(tokens) or "child_unspecified")
        if "режим" in t and "гост" in t:
            return Intent("switch", target="guest")
        if t in ("я ребенок", "я вика"):
            return Intent("switch", target="child1")
        if t == "я саша":
            return Intent("switch", target="child2")

    return None
