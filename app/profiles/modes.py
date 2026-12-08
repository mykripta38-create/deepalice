"""Роли, права и режимы. Права проверяются на сервере, а не промптом."""
from dataclasses import dataclass, field

PERMISSIONS: dict[str, set[str]] = {
    "adult": {
        "memory.personal.read", "memory.personal.write",
        "memory.family.read", "memory.family.write", "memory.settings",
    },
    "child": {"memory.personal.read", "memory.personal.write", "memory.family.read"},
    "guest": set(),
}

MODE_PROMPTS: dict[str, str] = {
    "adult": "",
    "child": (
        "Сейчас с тобой говорит ребёнок школьного возраста. Говори понятно, доброжелательно "
        "и с учётом детского возраста. Не обсуждай взрослые темы и насилие, не давай опасных "
        "советов. Если вопрос не для детей, мягко предложи спросить у родителей."
    ),
    "guest": (
        "Сейчас с тобой говорит гость. Не раскрывай личные данные членов семьи."
    ),
}

DEFAULT_MEMBERS = [
    ("adult1", "Взрослый 1", "adult"),
    ("adult2", "Взрослый 2", "adult"),
    ("child1", "Ребёнок 1", "child"),
    ("child2", "Ребёнок 2", "child"),
    ("guest", "Гость", "guest"),
]


def can(role: str, permission: str) -> bool:
    return permission in PERMISSIONS.get(role, set())


@dataclass
class Member:
    slot: str
    name: str
    role: str
    id: int | None = None
    settings: dict = field(default_factory=dict)
