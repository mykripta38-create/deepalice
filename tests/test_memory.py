import asyncio
import unittest

from app.core.router import Intent
from app.memory.long_term import M_NOT_READY, M_SLOW, MemoryService
from app.memory.short_term import History
from app.profiles.modes import Member
from tests.fakes import FakeRepo, FakeStorage, make_settings

ADULT = Member("adult1", "Взрослый 1", "adult", 1)
ADULT2 = Member("adult2", "Взрослый 2", "adult", 2)
CHILD = Member("child1", "Ребёнок 1", "child", 3)
CHILD2 = Member("child2", "Ребёнок 2", "child", 4)
GUEST = Member("guest", "Гость", "guest", 5)


def run(c):
    return asyncio.run(c)


def svc(repo=None, **kw):
    return MemoryService(FakeStorage(repo or FakeRepo()), make_settings(), **kw)


class MemoryTests(unittest.TestCase):
    def test_remember_and_dedupe(self):
        s = svc()
        r = Intent("remember", text="Миша любит динозавров")
        self.assertIn("Запомнила", run(s.execute(ADULT, r)))
        self.assertEqual(run(s.execute(ADULT, Intent("remember", text="миша любит динозавров."))), "Я это уже помню.")

    def test_no_db(self):
        s = MemoryService(FakeStorage(None), make_settings())
        self.assertEqual(run(s.execute(ADULT, Intent("remember", text="x"))), M_NOT_READY)
        self.assertEqual(run(s.context_for(ADULT)), [])

    def test_guest_cannot_write_child_cannot_write_family(self):
        s = svc()
        self.assertIn("Гостю", run(s.execute(GUEST, Intent("remember", text="что-то"))))
        self.assertIn("взрослые", run(s.execute(CHILD, Intent("remember", scope="family", text="что-то"))))
        self.assertIn("Запомнила", run(s.execute(CHILD, Intent("remember", text="люблю космос"))))

    def test_children_personal_memory_is_isolated_and_family_memory_is_shared(self):
        s = svc()
        self.assertIn("Запомнила", run(s.execute(CHILD, Intent("remember", text="люблю динозавров"))))
        self.assertIn("Запомнила", run(s.execute(CHILD2, Intent("remember", text="люблю космос"))))
        self.assertIn("для всей семьи", run(s.execute(ADULT, Intent("remember", scope="family", text="летом едем на Байкал"))))

        child1 = run(s.context_for(CHILD))
        child2 = run(s.context_for(CHILD2))
        self.assertIn("люблю динозавров", " ".join(child1))
        self.assertNotIn("люблю космос", " ".join(child1))
        self.assertIn("люблю космос", " ".join(child2))
        self.assertNotIn("люблю динозавров", " ".join(child2))
        self.assertIn("(семья) летом едем на Байкал", " ".join(child1))
        self.assertIn("(семья) летом едем на Байкал", " ".join(child2))

    def test_family_phrase_child_denied_adult_shared(self):
        from app.core.router import parse_intent

        phrase = "Запомни для всей семьи: в воскресенье мы идём гулять"
        intent = parse_intent(phrase)
        self.assertEqual(intent.kind, "remember")
        self.assertEqual(intent.scope, "family")
        self.assertEqual(intent.text, "в воскресенье мы идём гулять")

        repo = FakeRepo()
        s = svc(repo)

        child_reply = run(s.execute(CHILD, intent))
        self.assertIn("взрослые", child_reply)
        self.assertEqual(repo.mem, [], "ребёнок не должен создать personal вместо family")

        adult_reply = run(s.execute(ADULT, intent))
        self.assertIn("для всей семьи", adult_reply)
        self.assertEqual(len(repo.mem), 1)
        scope, member_id, text, _ = repo.mem[0]
        self.assertEqual(scope, "family")
        self.assertIsNone(member_id)
        self.assertEqual(text, "в воскресенье мы идём гулять")

        for member in (CHILD, CHILD2, ADULT, ADULT2):
            ctx = " ".join(run(s.context_for(member)))
            self.assertIn("(семья) в воскресенье мы идём гулять", ctx)

        run(s.execute(CHILD, Intent("remember", text="синяя кепка")))
        run(s.execute(CHILD2, Intent("remember", text="красные штаны")))
        self.assertIn("синяя кепка", " ".join(run(s.context_for(CHILD))))
        self.assertNotIn("синяя кепка", " ".join(run(s.context_for(CHILD2))))
        self.assertIn("красные штаны", " ".join(run(s.context_for(CHILD2))))
        self.assertNotIn("красные штаны", " ".join(run(s.context_for(CHILD))))

    def test_secrets_not_saved(self):
        repo = FakeRepo(); s = svc(repo)
        self.assertIn("не запоминаю", run(s.execute(ADULT, Intent("remember", text="пароль от wifi 12345"))))
        self.assertEqual(repo.mem, [])

    def test_personal_isolation(self):
        s = svc()
        run(s.execute(ADULT, Intent("remember", text="секретный подарок маме")))
        run(s.execute(ADULT, Intent("remember", scope="family", text="в субботу бассейн")))
        child_ctx = run(s.context_for(CHILD))
        self.assertEqual(child_ctx, ["(семья) в субботу бассейн"])
        self.assertEqual(run(s.context_for(GUEST)), [])
        self.assertEqual(run(s.context_for(ADULT2)), ["(семья) в субботу бассейн"])
        self.assertIn("секретный подарок маме", run(s.context_for(ADULT))[0])

    def test_list_and_forget(self):
        s = svc()
        self.assertEqual(run(s.execute(ADULT, Intent("list"))), "Пока ничего не помню.")
        run(s.execute(ADULT, Intent("remember", text="любит чай")))
        self.assertIn("любит чай", run(s.execute(ADULT, Intent("list"))))
        self.assertIn("1", run(s.execute(ADULT, Intent("forget", text="чай"))))
        self.assertIn("Ничего", run(s.execute(ADULT, Intent("forget", text="чай"))))
        self.assertIn("что именно", run(s.execute(ADULT, Intent("forget", text="а"))))
        self.assertIn("нет", run(s.execute(GUEST, Intent("list"))))

    def test_toggle_category(self):
        s = svc()
        self.assertIn("выключено", run(s.execute(ADULT, Intent("toggle", scope="family", enabled=False))))
        self.assertIn("выключено", run(s.execute(ADULT, Intent("remember", scope="family", text="что-то"))))
        run(s.execute(ADULT, Intent("toggle", scope="family", enabled=True)))
        self.assertIn("для всей семьи", run(s.execute(ADULT, Intent("remember", scope="family", text="что-то"))))
        self.assertIn("только взрослые", run(s.execute(CHILD, Intent("toggle", scope="family", enabled=False))))

    def test_slow_db_on_command(self):
        s = svc(FakeRepo(delay=0.3), op_timeout=0.05)
        self.assertEqual(run(s.execute(ADULT, Intent("remember", text="факт"))), M_SLOW)

    def test_slow_db_context_degrades_then_warms(self):
        async def scenario():
            repo = FakeRepo(); repo.mem.append(("personal", 1, "любит чай", "любит чай"))
            repo.delay = 0.4
            s = MemoryService(FakeStorage(repo), make_settings(context_timeout=0.05))
            first = await s.context_for(ADULT)
            await asyncio.sleep(1.0)
            second = await s.context_for(ADULT)
            return first, second

        first, second = run(scenario())
        self.assertEqual(first, [])
        self.assertEqual(second, ["любит чай"])


class HistoryTests(unittest.TestCase):
    def test_limit_and_isolation(self):
        h = History(turns=2)
        for i in range(4):
            h.add("s:adult1", f"q{i}", f"a{i}")
        got = h.get("s:adult1")
        self.assertEqual(len(got), 4)
        self.assertEqual(got[0], ("user", "q2"))
        self.assertEqual(h.get("s:child"), [])

    def test_ttl(self):
        t = [0.0]; h = History(ttl=10, clock=lambda: t[0])
        h.add("a", "q", "a"); t[0] = 11
        self.assertEqual(h.get("a"), [])


if __name__ == "__main__":
    unittest.main()
