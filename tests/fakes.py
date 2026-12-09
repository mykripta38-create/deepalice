import asyncio

from app.core.settings import Settings


def make_settings(**kw):
    base = dict(
        deepseek_api_key="test", deepseek_base_url="http://x", deepseek_model="m",
        deepseek_thinking="disabled", max_tokens=100, temperature=0.7, ai_timeout=5,
        reply_budget=0.5, allowed_skill_id="", log_level="INFO", system_prompt="SYS",
        adult_pin="1234", context_timeout=0.2,
    )
    base.update(kw)
    return Settings(**base)


class FakeAI:
    """ask принимает список сообщений; calls хранит текст пользователя, sent — все сообщения."""
    def __init__(self, answer="Привет!", delay=0.0, error=None):
        self.answer, self.delay, self.error = answer, delay, error
        self.calls, self.sent = [], []

    async def ask(self, messages):
        self.sent.append(messages)
        self.calls.append(messages[-1]["content"])
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return self.answer


class FakeRepo:
    def __init__(self, delay=0.0):
        self.mem = []  # (scope, member_id, text, norm)
        self.disabled = set()
        self.turns = []
        self.delay = delay
        self.pings = 0

    async def _wait(self):
        if self.delay:
            await asyncio.sleep(self.delay)

    async def ping(self):
        self.pings += 1

    async def is_memory_disabled(self, member_id, scope):
        return (member_id, scope) in self.disabled

    async def set_memory_disabled(self, member_id, scope, disabled):
        (self.disabled.add if disabled else self.disabled.discard)((member_id, scope))

    async def add_memory(self, scope, member_id, text, norm_):
        await self._wait()
        if any(m[0] == scope and m[1] == member_id and m[3] == norm_ for m in self.mem):
            return False
        self.mem.append((scope, member_id, text, norm_))
        return True

    async def list_memories(self, scope, member_id, limit=15):
        await self._wait()
        rows = [m[2] for m in self.mem if m[0] == scope and m[1] == member_id]
        return list(reversed(rows))[:limit]

    async def delete_memories(self, scope, member_id, needle):
        keep = [m for m in self.mem if not (m[0] == scope and m[1] == member_id and needle in m[3])]
        n = len(self.mem) - len(keep)
        self.mem = keep
        return n

    async def find_memories(self, scope, member_id, needle, limit=30):
        rows = [
            {"id": id(m), "text": m[2], "text_norm": m[3]}
            for i, m in enumerate(self.mem)
            if m[0] == scope and m[1] == member_id and needle in m[3]
        ]
        return rows[:limit]

    async def delete_memory_ids(self, scope, member_id, memory_ids):
        before = len(self.mem)
        wanted = set(memory_ids)
        self.mem = [
            m for i, m in enumerate(self.mem)
            if not (m[0] == scope and m[1] == member_id and id(m) in wanted)
        ]
        return before - len(self.mem)

    async def save_turn(self, session_id, device_key, member_id, user_text, assistant_text):
        self.turns.append((session_id, member_id, user_text, assistant_text))

    async def purge_old_messages(self, days):
        pass


class FakeStorage:
    def __init__(self, repo=None):
        self.repo = repo
        self.state = "ready" if repo else "off"


MEMBER_ROWS = [
    {"id": 1, "slot": "adult1", "name": "Взрослый 1", "role": "adult", "settings": {}},
    {"id": 2, "slot": "adult2", "name": "Взрослый 2", "role": "adult", "settings": {}},
    {"id": 3, "slot": "child1", "name": "Вика", "role": "child", "settings": {}},
    {"id": 4, "slot": "child2", "name": "Саша", "role": "child", "settings": {}},
    {"id": 5, "slot": "guest", "name": "Гость", "role": "guest", "settings": {}},
]
