"""Deterministic security regression tests for deferred answers."""
import asyncio
import unittest

from app.core.orchestrator import FALLBACK_THINKING, STALE_ANSWER, Orchestrator
from app.core.router import parse_intent
from app.memory.long_term import MemoryService
from app.memory.short_term import History
from app.profiles.users import ProfileManager
from tests.fakes import MEMBER_ROWS, FakeRepo, FakeStorage, make_settings
from tests.test_alice import make_body

SECRET = "PRIVATE-REGRESSION-5519"
DEVICE = "u1"


def body(text, session_id="s1", user_id=DEVICE):
    value = make_body(text)
    value["session"]["session_id"] = session_id
    value["session"]["user_id"] = user_id
    return value


class ControlledAI:
    def __init__(self):
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.calls = 0

    async def ask(self, messages):
        self.calls += 1
        if self.calls == 1:
            self.started.set()
            await self.release.wait()
            return SECRET
        return "SAFE-ANSWER"


class ControlledRepo(FakeRepo):
    def __init__(self):
        super().__init__()
        self.read_started = asyncio.Event()
        self.release_read = asyncio.Event()

    async def list_memories(self, scope, member_id, limit=15):
        self.read_started.set()
        await self.release_read.wait()
        return await super().list_memories(scope, member_id, limit)


def build(ai=None, repo=None, now=None, reply_budget=0.05, context_timeout=2.0, unlock_minutes=30):
    clock_value = now if now is not None else [0.0]
    clock = lambda: clock_value[0]
    settings = make_settings(reply_budget=reply_budget, context_timeout=context_timeout, adult_unlock_minutes=unlock_minutes)
    repository = repo or FakeRepo()
    storage = FakeStorage(repository)
    profiles = ProfileManager(settings, clock=clock)
    profiles.set_members(MEMBER_ROWS)
    history = History()
    orchestrator = Orchestrator(
        ai or ControlledAI(), settings, profiles,
        MemoryService(storage, settings), history, storage, clock=clock,
    )
    return orchestrator, profiles, repository, history, clock_value


async def unlock_adult(orchestrator):
    await orchestrator.handle(body("взрослый режим"))
    result = await orchestrator.handle(body("1234"))
    assert "Готово" in result[0], result


class DeferredAnswerSecurityTests(unittest.TestCase):
    def test_stale_pending_answer_is_rejected_even_if_pending_survives_switch(self):
        async def scenario():
            ai = ControlledAI()
            o, profiles, repo, history, _ = build(ai)
            await unlock_adult(o)
            first = await o.handle(body("личный вопрос"))
            self.assertEqual(first, (FALLBACK_THINKING, False))
            await ai.started.wait()
            # Меняем профиль напрямую: имитируем путь, при котором обычная очистка pending не сработала.
            profiles.handle(DEVICE, "детский режим Вики", parse_intent("детский режим Вики"))
            ai.release.set()
            pending = next(iter(o._pending.values()))
            await pending.task
            result = await o.handle(body("ответ"))
            self.assertEqual(result, (STALE_ANSWER, False))
            self.assertEqual(o._pending, {})
            self.assertEqual(repo.turns, [])
            self.assertEqual(history.get("s1:adult1"), [])

        asyncio.run(scenario())

    def test_normal_deferred_answer_is_delivered_once(self):
        async def scenario():
            ai = ControlledAI()
            o, profiles, repo, history, _ = build(ai)
            await unlock_adult(o)
            self.assertEqual(await o.handle(body("вопрос")), (FALLBACK_THINKING, False))
            await ai.started.wait()
            ai.release.set()
            pending = next(iter(o._pending.values()))
            await pending.task
            result = await o.handle(body("ответ"))
            self.assertEqual(result, (SECRET, False))
            self.assertEqual(o._pending, {})
            self.assertEqual(history.get("s1:adult1")[-1], ("assistant", SECRET))
            await asyncio.sleep(0)
            self.assertEqual(len(repo.turns), 1)

        asyncio.run(scenario())

    def test_foreign_device_cannot_read_or_remove_pending_answer(self):
        async def scenario():
            ai = ControlledAI()
            o, profiles, repo, history, _ = build(ai)
            await unlock_adult(o)
            await o.handle(body("вопрос"))
            await ai.started.wait()
            before = dict(o._pending)
            foreign = await o.handle(body("ответ", user_id="other-device"))
            self.assertNotEqual(foreign[0], SECRET)
            self.assertIn((DEVICE, "s1"), o._pending)
            ai.release.set()
            pending = next(iter(o._pending.values()))
            await pending.task
            owner = await o.handle(body("ответ"))
            self.assertEqual(owner, (SECRET, False))

        asyncio.run(scenario())

    def test_other_session_cannot_read_or_remove_pending_answer(self):
        async def scenario():
            ai = ControlledAI()
            o, profiles, repo, history, _ = build(ai)
            await unlock_adult(o)
            await o.handle(body("вопрос"))
            await ai.started.wait()
            before = dict(o._pending)
            foreign = await o.handle(body("ответ", session_id="session-2"))
            self.assertNotEqual(foreign[0], SECRET)
            self.assertEqual(o._pending, before)
            ai.release.set()
            pending = next(iter(o._pending.values()))
            await pending.task
            self.assertEqual(await o.handle(body("ответ")), (SECRET, False))

        asyncio.run(scenario())

    def test_ai_result_is_not_archived_if_access_changes_in_flight(self):
        async def scenario():
            ai = ControlledAI()
            o, profiles, repo, history, _ = build(ai, reply_budget=1.0)
            await unlock_adult(o)
            request = asyncio.create_task(o.handle(body("личный вопрос")))
            await ai.started.wait()
            profiles.handle(DEVICE, "детский режим Вики", parse_intent("детский режим Вики"))
            ai.release.set()
            result = await request
            self.assertEqual(result, (STALE_ANSWER, False))
            await asyncio.sleep(0)
            self.assertEqual(repo.turns, [])
            self.assertEqual(history.get("s1:adult1"), [])

        asyncio.run(scenario())

    def test_private_context_is_not_sent_to_ai_if_profile_changes_during_db_read(self):
        async def scenario():
            ai = ControlledAI()
            repo = ControlledRepo()
            repo.mem.append(("personal", 1, SECRET, "private-regression-5519"))
            o, profiles, _, history, _ = build(ai=ai, repo=repo, reply_budget=1.0)
            await unlock_adult(o)

            request = asyncio.create_task(o.handle(body("обычный вопрос")))
            await repo.read_started.wait()

            # Переключение происходит, пока запрос ещё ожидает чтения приватной памяти.
            profiles.handle(DEVICE, "детский режим Вики", parse_intent("детский режим Вики"))
            repo.release_read.set()

            result = await request
            self.assertEqual(result, (STALE_ANSWER, False))
            self.assertEqual(ai.calls, 0, "DeepSeek не должен получить запрос со старой памятью")
            self.assertEqual(history.get("s1:adult1"), [])

        asyncio.run(scenario())

    def test_memory_list_is_not_returned_after_access_changes(self):
        async def scenario():
            repo = ControlledRepo()
            o, profiles, _, history, _ = build(repo=repo, reply_budget=1.0)
            repo.mem.append(("personal", 1, "PRIVATE-FACT-8891", "private-fact-8891"))
            await unlock_adult(o)
            request = asyncio.create_task(o.handle(body("что ты помнишь")))
            await repo.read_started.wait()
            profiles.handle(DEVICE, "режим гостя", parse_intent("режим гостя"))
            repo.release_read.set()
            result = await request
            self.assertEqual(result, (STALE_ANSWER, False))
            self.assertNotIn("8891", result[0])

        asyncio.run(scenario())

    def test_expiry_invalidates_epoch_and_pending(self):
        async def scenario():
            ai = ControlledAI()
            o, profiles, repo, history, now = build(ai, unlock_minutes=1)
            await unlock_adult(o)
            await o.handle(body("вопрос"))
            await ai.started.wait()
            now[0] = 61
            ai.release.set()
            pending = next(iter(o._pending.values()))
            await pending.task
            result = await o.handle(body("ответ"))
            self.assertEqual(result, (STALE_ANSWER, False))
            self.assertEqual(profiles.current(DEVICE).role, "guest")

        asyncio.run(scenario())

    def test_sliding_window_refresh_and_expiry_are_explicit(self):
        async def scenario():
            o, profiles, repo, history, now = build()
            await unlock_adult(o)
            state = profiles._states[DEVICE]
            original_deadline = state.adult_until
            now[0] = 10
            profiles.current(DEVICE)
            self.assertGreater(state.adult_until, original_deadline)
            original_epoch = profiles.epoch(DEVICE)
            now[0] = state.adult_until + 1
            profiles.current(DEVICE)
            self.assertGreater(profiles.epoch(DEVICE), original_epoch)
            self.assertFalse(profiles.is_valid(DEVICE, "adult1", original_epoch))

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
