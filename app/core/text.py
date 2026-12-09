"""Нормализация русской речи и разбор цифр."""
import re

_DIGIT_WORDS = {
    "ноль": "0", "нуль": "0", "один": "1", "одна": "1", "два": "2", "две": "2",
    "три": "3", "четыре": "4", "пять": "5", "шесть": "6", "семь": "7",
    "восемь": "8", "девять": "9",
}


def norm(text: str) -> str:
    t = text.lower().replace("ё", "е")
    t = re.sub(r"[^\w\s]|_", " ", t)
    return " ".join(t.split())


def extract_digits(text: str) -> str:
    """«один два 3 4» -> «1234». Нужен для голосового ввода PIN."""
    out = []
    for tok in norm(text).split():
        if tok.isdigit():
            out.append(tok)
        elif tok in _DIGIT_WORDS:
            out.append(_DIGIT_WORDS[tok])
    return "".join(out)


_SECRET_RE = re.compile(
    r"(парол|password|passwd|api[\s_-]?key|апи[\s_-]?ключ|токен|token|secret[\s_-]?key|"
    r"секретн\w*\s+(?:ключ|код|слово)|"
    r"пин[\s-]?код|\bпин\b|\bpin\b|\bcvv\b|\bcvc\b|sk-[A-Za-z0-9_-]{12,})",
    re.IGNORECASE,
)
_LONG_NUMBER_RE = re.compile(r"\d(?:[\s-]?\d){9,}")


def looks_secret(text: str) -> bool:
    """Пароли, ключи и длинные номера (карты, документы) не сохраняем."""
    return bool(_SECRET_RE.search(text) or _LONG_NUMBER_RE.search(text))
