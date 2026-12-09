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
        context = ("device", "session", "adult1", 1)
        prompt = run(s.execute(ADULT, Intent("forget", text="чай"), confirmation_context=context))
        self.assertIn("Скажите «да»", prompt)
        self.assertIn("Забыла записей: 1", run(s.confirm_pending(ADULT, "да", context)))
        self.assertIn("Ничего", run(s.execute(ADULT, Intent("forget", text="чай"), confirmation_context=context)))
        self.assertIn("что именно", run(s.execute(ADULT, Intent("forget", text="а"), confirmation_context=context)))
        self.assertIn("нет", run(s.execute(GUEST, Intent("list"))))

    def test_list_scopes_respect_profile_acl_for_all_roles(self):
        repo = FakeRepo()
        repo.mem.extend([
            ("personal", 1, "личная запись взрослого", "личная запись взрослого"),
            ("personal", 3, "синяя кепка Вики", "синяя кепка вики"),
            ("personal", 4, "красные штаны Саши", "красные штаны саши"),
            ("family", None, "15 января музей", "15 января музей"),
        ])
        s = svc(repo)

        # «Обо мне» возвращает только личные записи текущего профиля.
        for member, own, private in (
            (ADULT, "личная запись взрослого", ("синяя кепка Вики", "красные штаны Саши")),
            (CHILD, "синяя кепка Вики", ("личная запись взрослого", "красные штаны Саши")),
            (CHILD2, "красные штаны Саши", ("личная запись взрослого", "синяя кепка Вики")),
        ):
            reply = run(s.execute(member, Intent("list", scope="personal")))
            self.assertIn(own, reply)
            for hidden in private:
                self.assertNotIn(hidden, reply)

        # «О семье» возвращает только общие записи, не личные.
        for member in (ADULT, CHILD, CHILD2):
            reply = run(s.execute(member, Intent("list", scope="family")))
            self.assertIn("15 января музей", reply)
            self.assertNotIn("личная запись взрослого", reply)
            self.assertNotIn("синяя кепка Вики", reply)
            self.assertNotIn("красные штаны Саши", reply)

        # Общий запрос объединяет только разрешённые текущему профилю категории.
        expected = (
            (ADULT, ("личная запись взрослого", "15 января музей"), ("синяя кепка Вики", "красные штаны Саши")),
            (CHILD, ("синяя кепка Вики", "15 января музей"), ("личная запись взрослого", "красные штаны Саши")),
            (CHILD2, ("красные штаны Саши", "15 января музей"), ("личная запись взрослого", "синяя кепка Вики")),
        )
        for member, visible, hidden in expected:
            reply = run(s.execute(member, Intent("list", scope="all")))
            for fact in visible:
                self.assertIn(fact, reply)
            for fact in hidden:
                self.assertNotIn(fact, reply)

        # Гость не видит ни одну категорию, включая общий список.
        for scope in ("personal", "family", "all"):
            reply = run(s.execute(GUEST, Intent("list", scope=scope)))
            self.assertNotIn("15 января музей", reply)
            self.assertNotIn("личная запись взрослого", reply)
            self.assertNotIn("синяя кепка Вики", reply)
            self.assertNotIn("красные штаны Саши", reply)
        self.assertIn("недоступна", run(s.execute(GUEST, Intent("list", scope="all"))))

    def test_list_all_when_only_family_or_no_memory(self):
        repo = FakeRepo()
        repo.mem.append(("family", None, "семейная прогулка", "семейная прогулка"))
        s = svc(repo)
        adult_reply = run(s.execute(ADULT, Intent("list", scope="all")))
        child_reply = run(s.execute(CHILD, Intent("list", scope="all")))
        self.assertIn("семейная прогулка", adult_reply)
        self.assertIn("семейная прогулка", child_reply)
        self.assertNotIn("о тебе:", adult_reply)
        self.assertEqual(run(s.execute(ADULT2, Intent("list", scope="all"))), "Я помню: о семье: семейная прогулка.")
        self.assertEqual(run(s.execute(CHILD2, Intent("list", scope="all"))), "Я помню: о семье: семейная прогулка.")

        empty = svc(FakeRepo())
        self.assertEqual(run(empty.execute(ADULT, Intent("list", scope="all"))), "Пока ничего не помню.")
        self.assertEqual(run(empty.execute(CHILD, Intent("list", scope="all"))), "Пока ничего не помню.")

    def test_toggle_category(self):
        s = svc()
        self.assertIn("выключено", run(s.execute(ADULT, Intent("toggle", scope="family", enabled=False))))
        self.assertIn("выключено", run(s.execute(ADULT, Intent("remember", scope="family", text="что-то"))))
        run(s.execute(ADULT, Intent("toggle", scope="family", enabled=True)))
        self.assertIn("для всей семьи", run(s.execute(ADULT, Intent("remember", scope="family", text="что-то"))))
        self.assertIn("только взрослые", run(s.execute(CHILD, Intent("toggle", scope="family", enabled=False))))


    def test_context_keeps_family_quota_when_personal_memory_is_large(self):
        repo = FakeRepo()
        for i in range(12):
            repo.mem.append(("personal", 1, f"личный факт {i}", f"личный факт {i}"))
        for i in range(10):
            repo.mem.append(("family", None, f"семейный факт {i}", f"семейный факт {i}"))
        got = run(svc(repo).context_for(ADULT))
        self.assertEqual(sum(not x.startswith("(семья) ") for x in got), 8)
        self.assertEqual(sum(x.startswith("(семья) ") for x in got), 7)
        self.assertEqual(len(got), 15)

    def test_disabled_memory_is_not_in_model_context(self):
        repo = FakeRepo()
        repo.mem.extend([
            ("personal", 1, "личный факт", "личный факт"),
            ("family", None, "семейный факт", "семейный факт"),
        ])
        member = Member("adult1", "Взрослый 1", "adult", 1, {"memory_disabled": ["personal", "family"]})
        self.assertEqual(run(svc(repo).context_for(member)), [])

    def test_toggle_updates_current_member_context_immediately(self):
        repo = FakeRepo()
        repo.mem.append(("family", None, "семейный факт", "семейный факт"))
        s = svc(repo)
        member = Member("adult1", "Взрослый 1", "adult", 1, {})
        self.assertIn("семейный факт", " ".join(run(s.context_for(member))))
        run(s.execute(member, Intent("toggle", scope="family", enabled=False)))
        self.assertEqual(run(s.context_for(member)), [])

    def test_toggle_invalidates_in_flight_context_read(self):
        async def scenario():
            repo = FakeRepo(delay=0.05)
            repo.mem.append(("family", None, "семейный факт", "семейный факт"))
            s = svc(repo)
            member = Member("adult1", "Взрослый 1", "adult", 1, {})
            first_read = asyncio.create_task(s.context_for(member))
            await asyncio.sleep(0.01)
            await s.execute(member, Intent("toggle", scope="family", enabled=False))
            return await first_read

        self.assertEqual(run(scenario()), [])

    def test_forget_fuzzy_requires_profile_bound_confirmation(self):
        repo = FakeRepo()
        repo.mem.extend([
            ("personal", 1, "любит зелёный чай", "любит зеленый чай"),
            ("family", None, "покупаем зелёный чай", "покупаем зеленый чай"),
        ])
        s = svc(repo)
        context = ("device", "session", "adult1", 4)
        prompt = run(s.execute(ADULT, Intent("forget", text="чай"), confirmation_context=context))
        self.assertIn("Скажите «да»", prompt)
        self.assertEqual(len(repo.mem), 2)
        self.assertIn("Забыла записей: 2", run(s.confirm_pending(ADULT, "да", context)))
        self.assertEqual(repo.mem, [])

    def test_forget_confirmation_cannot_cross_profile_or_expire(self):
        now = [0.0]
        repo = FakeRepo()
        repo.mem.append(("personal", 1, "любит чай", "любит чай"))
        s = MemoryService(FakeStorage(repo), make_settings(), clock=lambda: now[0])
        context = ("device", "session", "adult1", 2)
        run(s.execute(ADULT, Intent("forget", text="чай"), confirmation_context=context))
        self.assertIsNone(run(s.confirm_pending(ADULT, "да", ("device", "session", "adult2", 2))))
        now[0] = 61
        self.assertIn("истекло", run(s.confirm_pending(ADULT, "да", context)))
        self.assertEqual(len(repo.mem), 1)

    def test_pin_secret_variants_and_spoken_digits_are_rejected(self):
        s = svc()
        for value in ("мой пин 1234", "пин один два три четыре", "мой PIN 1 2 3 4"):
            reply = run(s.execute(ADULT, Intent("remember", text=value)))
            self.assertIn("не запоминаю", reply)
        self.assertIn("Запомнила", run(s.execute(ADULT, Intent("remember", text="встреча 12 мая"))))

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
