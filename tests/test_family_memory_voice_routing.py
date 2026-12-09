import asyncio
import unittest

from app.core.router import parse_intent
from app.core.orchestrator import Orchestrator
from app.memory.long_term import MemoryService
from app.memory.short_term import History
from app.profiles.users import ProfileManager
from tests.fakes import MEMBER_ROWS, FakeAI, FakeRepo, FakeStorage, make_settings
from tests.test_alice import make_body


def make_orchestrator(ai=None, repo=None):
    settings = make_settings()
    storage = FakeStorage(repo)
    profiles = ProfileManager(settings)
    profiles.set_members(MEMBER_ROWS)
    return Orchestrator(
        ai or FakeAI(),
        settings,
        profiles,
        MemoryService(storage, settings),
        History(),
        storage,
    )


def run(coro):
    return asyncio.run(coro)


class FamilyMemoryVoiceRoutingTests(unittest.TestCase):
    def test_family_scope_phrases_and_save_verbs_are_parsed_locally(self):
        cases = (
            ("запомни для семейной памяти в пятницу бассейн", "в пятницу бассейн"),
            ("запомни и для семейной памяти в четверг гараж", "в четверг гараж"),
            ("запомни и для всей семьи в понедельник лезем на стол", "в понедельник лезем на стол"),
            ("запиши в семейную память в понедельник лезем на стол", "в понедельник лезем на стол"),
            ("сохрани для всей семьи завтра гости", "завтра гости"),
            ("занеси в общую память поездку к бабушке", "поездку к бабушке"),
            ("добавь для семейной памяти правило обувь в прихожей", "правило обувь в прихожей"),
            ("внеси для семьи ужин в семь", "ужин в семь"),
        )
        for phrase, expected_text in cases:
            with self.subTest(phrase=phrase):
                intent = parse_intent(phrase)
                self.assertIsNotNone(intent)
                self.assertEqual(intent.kind, "remember")
                self.assertEqual(intent.scope, "family")
                self.assertEqual(intent.text, expected_text)

        # Обычные бытовые команды с теми же глаголами не должны попадать в память.
        self.assertIsNone(parse_intent("добавь соль в суп"))
        self.assertIsNone(parse_intent("сохрани фото на потом"))

    def test_adult_family_phrase_is_written_to_family_scope(self):
        repo = FakeRepo()
        orchestrator = make_orchestrator(repo=repo)

        async def scenario():
            await orchestrator.handle(make_body("включи взрослый режим"))
            await orchestrator.handle(make_body("1234"))
            return await orchestrator.handle(
                make_body("запиши в семейную память в понедельник лезем на стол")
            )

        reply, _ = run(scenario())
        self.assertEqual(reply, "Запомнила для всей семьи.")
        self.assertEqual(len(repo.mem), 1)
        self.assertEqual(repo.mem[0][0], "family")
        self.assertIsNone(repo.mem[0][1])
        self.assertEqual(repo.mem[0][2], "в понедельник лезем на стол")

    def test_child_family_write_is_refused_without_calling_ai(self):
        ai = FakeAI("Я записала это в семейную память.")
        repo = FakeRepo()
        orchestrator = make_orchestrator(ai=ai, repo=repo)

        async def scenario():
            await orchestrator.handle(make_body("включи режим Вики"))
            return await orchestrator.handle(
                make_body("запиши в семейную память в понедельник лезем на стол")
            )

        reply, _ = run(scenario())
        self.assertEqual(reply, "Семейную память меняют только взрослые.")
        self.assertEqual(repo.mem, [])
        self.assertEqual(ai.calls, [])

    def test_personal_save_remains_personal(self):
        repo = FakeRepo()
        orchestrator = make_orchestrator(repo=repo)

        async def scenario():
            await orchestrator.handle(make_body("включи режим Вики"))
            return await orchestrator.handle(make_body("запомни моя любимая кепка синяя"))

        reply, _ = run(scenario())
        self.assertEqual(reply, "Запомнила в личную память.")
        self.assertEqual(len(repo.mem), 1)
        self.assertEqual(repo.mem[0][0], "personal")
        self.assertEqual(repo.mem[0][1], 3)


if __name__ == "__main__":
    unittest.main()
