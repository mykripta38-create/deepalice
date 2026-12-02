import asyncio
import unittest

from app.core.errors import AIError
from app.core.orchestrator import (
    AI_FAILED, FALLBACK_THINKING, GREETING, NOT_CONFIGURED, STILL_THINKING, Orchestrator,
)
from app.core.settings import Settings
from tests.test_alice import make_body


def make_settings(**kw):
    base = dict(
        deepseek_api_key="test", deepseek_base_url="http://x", deepseek_model="m",
        deepseek_thinking="disabled", max_tokens=100, temperature=0.7, ai_timeout=5,
        reply_budget=0.1, allowed_skill_id="", log_level="INFO", system_prompt="p",
    )
    base.update(kw)
    return Settings(**base)


class FakeAI:
    def __init__(self, answer="Привет!", delay=0.0, error=None):
        self.answer, self.delay, self.error, self.calls = answer, delay, error, []

    async def ask(self, text):
        self.calls.append(text)
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return self.answer


def run(coro):
    return asyncio.run(coro)


class OrchestratorTests(unittest.TestCase):
    def test_ping(self):
        o = Orchestrator(FakeAI(), make_settings())
        self.assertEqual(run(o.handle(make_body("ping"))), ("pong", False))

    def test_empty_utterance_greets_without_calling_ai(self):
        ai = FakeAI()
        o = Orchestrator(ai, make_settings())
        self.assertEqual(run(o.handle(make_body("", new=True))), (GREETING, False))
        self.assertEqual(ai.calls, [])

    def test_normal_answer(self):
        o = Orchestrator(FakeAI("Москва"), make_settings())
        self.assertEqual(run(o.handle(make_body("столица России"))), ("Москва", False))

    def test_missing_key(self):
        ai = FakeAI()
        o = Orchestrator(ai, make_settings(deepseek_api_key=""))
        self.assertEqual(run(o.handle(make_body("вопрос")))[0], NOT_CONFIGURED)
        self.assertEqual(ai.calls, [])

    def test_ai_error_does_not_raise(self):
        o = Orchestrator(FakeAI(error=AIError("boom")), make_settings())
        self.assertEqual(run(o.handle(make_body("вопрос")))[0], AI_FAILED)

    def test_unexpected_error_does_not_raise(self):
        o = Orchestrator(FakeAI(error=RuntimeError("boom")), make_settings())
        self.assertEqual(run(o.handle(make_body("вопрос")))[0], AI_FAILED)

    def test_slow_ai_deferred_then_delivered(self):
        async def scenario():
            o = Orchestrator(FakeAI("Длинный ответ", delay=0.3), make_settings(reply_budget=0.05))
            first = await o.handle(make_body("сложный вопрос"))
            during = await o.handle(make_body("ответ"))
            await asyncio.sleep(0.4)
            final = await o.handle(make_body("Ответ!"))
            again = await o.handle(make_body("ответ"))
            return first, during, final, again

        first, during, final, again = run(scenario())
        self.assertEqual(first, (FALLBACK_THINKING, False))
        self.assertEqual(during, (STILL_THINKING, False))
        self.assertEqual(final, ("Длинный ответ", False))
        # после выдачи отложенного ответа «ответ» — уже обычная реплика
        self.assertNotEqual(again[0], "Длинный ответ".upper())

    def test_new_question_drops_pending(self):
        async def scenario():
            ai = FakeAI("X", delay=0.2)
            o = Orchestrator(ai, make_settings(reply_budget=0.05))
            await o.handle(make_body("первый"))
            await o.handle(make_body("второй"))
            return ai.calls, list(o._pending)

        calls, pending = run(scenario())
        self.assertEqual(calls, ["первый", "второй"])
        self.assertEqual(len(pending), 1)

    def test_failed_background_task_reported(self):
        async def scenario():
            o = Orchestrator(FakeAI(delay=0.1, error=AIError("x")), make_settings(reply_budget=0.02))
            await o.handle(make_body("вопрос"))
            await asyncio.sleep(0.2)
            return await o.handle(make_body("ответ"))

        self.assertEqual(run(scenario())[0], AI_FAILED)

    def test_pending_expires(self):
        t = [0.0]

        async def scenario():
            o = Orchestrator(FakeAI(delay=0.1), make_settings(reply_budget=0.02), clock=lambda: t[0])
            await o.handle(make_body("вопрос"))
            t[0] = 1000.0
            o._purge()
            return len(o._pending)

        self.assertEqual(run(scenario()), 0)


if __name__ == "__main__":
    unittest.main()
