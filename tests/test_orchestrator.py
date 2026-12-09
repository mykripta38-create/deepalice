import asyncio
import unittest

from app.core.context import build_messages
from app.core.router import parse_intent
from app.core.errors import AIError
from app.core.orchestrator import (
    AI_FAILED, FALLBACK_THINKING, GREETING, NOT_CONFIGURED, STILL_THINKING, STALE_ANSWER, Orchestrator,
)
from app.memory.long_term import MemoryService
from app.memory.short_term import History
from app.profiles.users import ProfileManager
from tests.fakes import MEMBER_ROWS, FakeAI, FakeRepo, FakeStorage, make_settings
from tests.test_alice import make_body


def make_orch(ai=None, repo=None, **kw):
    settings = make_settings(**kw)
    storage = FakeStorage(repo)
    profiles = ProfileManager(settings)
    profiles.set_members(MEMBER_ROWS)
    orch = Orchestrator(ai or FakeAI(), settings, profiles, MemoryService(storage, settings), History(), storage)
    return orch


def run(coro):
    return asyncio.run(coro)


class OrchestratorTests(unittest.TestCase):
    def test_ping_and_greeting(self):
        o = make_orch()
        self.assertEqual(run(o.handle(make_body("ping"))), ("pong", False))
        ai = FakeAI()
        o = make_orch(ai)
        self.assertEqual(run(o.handle(make_body("", new=True))), (GREETING, False))
        self.assertEqual(ai.calls, [])

    def test_warm_on_new_session(self):
        repo = FakeRepo()
        o = make_orch(repo=repo)

        async def scenario():
            await o.handle(make_body("", new=True))
            await asyncio.sleep(0.01)

        run(scenario())
        self.assertEqual(repo.pings, 1)

    def test_normal_answer_and_history_saved(self):
        repo = FakeRepo()
        o = make_orch(FakeAI("Москва"), repo)

        async def scenario():
            r = await o.handle(make_body("столица России"))
            await asyncio.sleep(0.01)
            return r

        self.assertEqual(run(scenario()), ("Москва", False))
        self.assertEqual(repo.turns[0][2:], ("столица России", "Москва"))

    def test_missing_key_and_errors(self):
        self.assertEqual(run(make_orch(deepseek_api_key="").handle(make_body("вопрос")))[0], NOT_CONFIGURED)
        self.assertEqual(run(make_orch(FakeAI(error=AIError("x"))).handle(make_body("в")))[0], AI_FAILED)
        self.assertEqual(run(make_orch(FakeAI(error=RuntimeError("x"))).handle(make_body("в")))[0], AI_FAILED)

    def test_works_without_db(self):
        o = make_orch(FakeAI("ок"))
        self.assertEqual(run(o.handle(make_body("вопрос"))), ("ок", False))

    def test_history_goes_to_model(self):
        ai = FakeAI("ответ")
        o = make_orch(ai)

        async def scenario():
            await o.handle(make_body("первый"))
            await o.handle(make_body("второй"))

        run(scenario())
        roles = [m["role"] for m in ai.sent[1]]
        self.assertEqual(roles, ["system", "user", "assistant", "user"])

    def test_slow_ai_deferred_then_delivered(self):
        async def scenario():
            o = make_orch(FakeAI("Длинный", delay=0.3), reply_budget=0.05)
            first = await o.handle(make_body("сложный"))
            during = await o.handle(make_body("ответ"))
            await asyncio.sleep(0.4)
            final = await o.handle(make_body("Ответ!"))
            return first, during, final

        first, during, final = run(scenario())
        self.assertEqual(first, (FALLBACK_THINKING, False))
        self.assertEqual(during, (STILL_THINKING, False))
        self.assertEqual(final, ("Длинный", False))

    def test_profile_switch_and_pin_not_sent_to_ai(self):
        ai = FakeAI()
        o = make_orch(ai)

        async def scenario():
            a = await o.handle(make_body("включи взрослый режим"))
            b = await o.handle(make_body("1234"))
            return a, b

        a, b = run(scenario())
        self.assertIn("PIN", a[0]); self.assertIn("Готово", b[0])
        self.assertEqual(ai.calls, [])

    def test_memory_flow_and_child_isolation(self):
        ai = FakeAI("ок")
        repo = FakeRepo()
        o = make_orch(ai, repo)

        async def scenario():
            await o.handle(make_body("включи взрослый режим"))
            await o.handle(make_body("один два три четыре"))
            saved1 = await o.handle(make_body("запомни что мы дарим маме сертификат"))
            saved2 = await o.handle(make_body("запомни для семьи что в субботу бассейн"))
            saved3 = await o.handle(make_body("запомни и для всей семьи: в понедельник лезем на стол"))
            saved4 = await o.handle(make_body("запомни для семейной памяти: в четверг гараж"))
            await o.handle(make_body("что подарим маме"))
            o.memory._cache.clear()
            await o.handle(make_body("включи детский режим Вики"))
            await o.handle(make_body("что у нас в субботу"))
            return saved1[0], saved2[0], saved3[0], saved4[0]

        s1, s2, s3, s4 = run(scenario())
        self.assertEqual(s1, "Запомнила в личную память.")
        self.assertEqual(s2, "Запомнила для всей семьи.")
        self.assertEqual(s3, "Запомнила для всей семьи.")
        self.assertEqual(s4, "Запомнила для всей семьи.")
        adult_sys = ai.sent[0][0]["content"]
        child_sys = ai.sent[1][0]["content"]
        self.assertIn("сертификат", adult_sys)
        self.assertNotIn("сертификат", child_sys)
        self.assertIn("(семья) в субботу бассейн", child_sys)
        self.assertIn("ребёнок школьного возраста", child_sys)
        self.assertEqual(len(ai.sent[1]), 2)
        self.assertEqual([m["role"] for m in ai.sent[1]], ["system", "user"])



    def test_memory_database_error_never_claims_success_or_calls_ai(self):
        class FailingRepo(FakeRepo):
            async def add_memory(self, scope, member_id, text, norm_):
                raise RuntimeError("database unavailable")

        ai = FakeAI("я сохранила")
        o = make_orch(ai, FailingRepo())
        async def scenario():
            switch_reply = await o.handle(make_body("включи взрослый режим"))
            pin_reply = await o.handle(make_body("один два три четыре"))
            reply = await o.handle(make_body("запомни для всей семьи: поездка в музей"))
            return switch_reply, pin_reply, reply

        switch_reply, pin_reply, reply = run(scenario())
        self.assertEqual(switch_reply[0], "Назовите PIN-код.")
        self.assertIn("Готово. Активен профиль:", pin_reply[0])
        self.assertEqual(reply[0], "Не получилось обратиться к памяти. Попробуйте ещё раз.")
        self.assertNotIn("Запомнила", reply[0])
        self.assertEqual(ai.calls, [])

    def test_children_cannot_write_family_memory_but_can_write_personal(self):
        for slot, name in (("child1", "Вика"), ("child2", "Саша")):
            repo = FakeRepo()
            ai = FakeAI("я это сохраню для всей семьи")
            o = make_orch(ai, repo)
            phrase = f"включи режим {name}"
            o.profiles.handle("u1", phrase, parse_intent(phrase))

            family_reply = run(o.handle(make_body(
                "запомни для всей семьи: секретный план"
            )))
            self.assertEqual(family_reply[0], "Семейную память меняют только взрослые.")
            self.assertEqual(repo.mem, [])
            self.assertEqual(ai.calls, [])

            personal_reply = run(o.handle(make_body(
                "запомни: моя любимая книга"
            )))
            self.assertEqual(personal_reply[0], "Запомнила в личную память.")
            self.assertEqual(
                repo.mem,
                [("personal", 3 if slot == "child1" else 4,
                  "моя любимая книга", "моя любимая книга")],
            )
            self.assertEqual(ai.calls, [])

    def test_switch_during_memory_read_blocks_private_context_from_ai(self):
        async def scenario():
            ai = FakeAI("не должно быть вызвано")
            repo = FakeRepo()
            repo.mem.append(("personal", 3, "секрет Вики", "секрет вики"))
            o = make_orch(ai, repo)
            o.profiles.handle("u1", "включи режим Вики", parse_intent("включи режим Вики"))
            entered, release = asyncio.Event(), asyncio.Event()
            original = o.memory.context_for

            async def blocked_context(member):
                entered.set()
                await release.wait()
                return await original(member)

            o.memory.context_for = blocked_context
            task = asyncio.create_task(o.handle(make_body("вопрос Вики")))
            await entered.wait()
            o.profiles.handle("u1", "включи режим Саши", parse_intent("включи режим Саши"))
            release.set()
            result = await task
            await asyncio.sleep(0)
            return o, ai, repo, result

        o, ai, repo, result = run(scenario())
        self.assertEqual(result, (STALE_ANSWER, False))
        self.assertEqual(ai.calls, [])
        self.assertEqual(o.history.get("s1:child1"), [])
        self.assertEqual(o.history.get("s1:child2"), [])
        self.assertEqual(repo.turns, [])

    def test_switch_during_pending_ai_discards_stale_answer_and_archive(self):
        async def scenario():
            started, release = asyncio.Event(), asyncio.Event()

            class BlockingAI:
                def __init__(self):
                    self.sent = []

                async def ask(self, messages):
                    self.sent.append(messages)
                    started.set()
                    await release.wait()
                    return "ответ Вики"

            ai = BlockingAI()
            repo = FakeRepo()
            o = make_orch(ai, repo, reply_budget=0.05)
            o.profiles.handle("u1", "включи режим Вики", parse_intent("включи режим Вики"))
            first = await o.handle(make_body("вопрос Вики"))
            await started.wait()
            o.profiles.handle("u1", "включи режим Саши", parse_intent("включи режим Саши"))
            release.set()
            await asyncio.sleep(0.02)
            return o, repo, first

        o, repo, first = run(scenario())
        self.assertEqual(first, (FALLBACK_THINKING, False))
        self.assertEqual(o.history.get("s1:child1"), [])
        self.assertEqual(o.history.get("s1:child2"), [])
        self.assertEqual(repo.turns, [])

    def test_short_term_history_is_separate_for_two_children_in_same_session(self):
        ai = FakeAI("ответ")
        o = make_orch(ai)

        async def scenario():
            o.profiles.handle("u1", "включи режим Вики", parse_intent("включи режим Вики"))
            await o.handle(make_body("вопрос Вики"))
            o.profiles.handle("u1", "включи режим Саши", parse_intent("включи режим Саши"))
            await o.handle(make_body("вопрос Саши"))

        run(scenario())
        self.assertEqual([m["role"] for m in ai.sent[1]], ["system", "user"])
        self.assertEqual(ai.sent[1][-1]["content"], "вопрос Саши")

    def test_guest_gets_no_memory_in_prompt(self):
        ai = FakeAI("ок"); repo = FakeRepo()
        repo.mem.append(("family", None, "семейный факт", "семейный факт"))
        o = make_orch(ai, repo)
        run(o.handle(make_body("привет, как дела")))
        self.assertNotIn("семейный факт", ai.sent[0][0]["content"])


class ContextTests(unittest.TestCase):
    def test_build_messages(self):
        s = make_settings()
        m = build_messages(s, "child", ["факт"], [("user", "q"), ("assistant", "a")], "новый")
        self.assertEqual([x["role"] for x in m], ["system", "user", "assistant", "user"])
        self.assertIn("SYS", m[0]["content"]); self.assertIn("факт", m[0]["content"])
        self.assertEqual(m[-1]["content"], "новый")

    def test_memory_cap(self):
        m = build_messages(make_settings(), "adult", ["я" * 1000, "б" * 1000], [], "q")
        self.assertNotIn("б" * 100, m[0]["content"])


if __name__ == "__main__":
    unittest.main()
