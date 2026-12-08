import unittest

from app.core.router import parse_intent
from app.profiles.users import ProfileManager
from tests.fakes import MEMBER_ROWS, make_settings


def say(pm, text, dev="d1"):
    return pm.handle(dev, text, parse_intent(text))


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.t = [0.0]
        self.pm = ProfileManager(make_settings(), clock=lambda: self.t[0])
        self.pm.set_members(MEMBER_ROWS)

    def test_default_is_guest(self):
        self.assertEqual(self.pm.current("d1").role, "guest")

    def test_ambiguous_child_mode_asks_which_child(self):
        reply = say(self.pm, "включи детский режим")
        self.assertIn("Вики или Саши", reply)
        self.assertEqual(self.pm.current("d1").slot, "guest")

    def test_explicit_child_mode_without_pin(self):
        reply = say(self.pm, "включи детский режим Вики")
        self.assertIn("Вика", reply)
        self.assertEqual(self.pm.current("d1").slot, "child1")

    def test_profile_state_resets_to_safe_default_after_restart(self):
        say(self.pm, "включи режим Саши")
        self.assertEqual(self.pm.current("d1").slot, "child2")
        restarted = ProfileManager(make_settings(), clock=lambda: self.t[0])
        restarted.set_members(MEMBER_ROWS)
        self.assertEqual(restarted.current("d1").slot, "guest")

    def test_two_children_have_independent_profiles(self):
        reply = say(self.pm, "включи детский режим второго ребёнка")
        self.assertIn("Саша", reply)
        self.assertEqual(self.pm.current("d1").slot, "child2")
        self.assertEqual(self.pm.current("d1").id, 4)
        say(self.pm, "включи детский режим первого ребёнка")
        self.assertEqual(self.pm.current("d1").slot, "child1")
        self.assertEqual(self.pm.current("d1").id, 3)

    def test_status_speaks_exact_active_child_profile(self):
        say(self.pm, "включи режим второго ребенка")
        self.assertEqual(
            say(self.pm, "Алиса, какой режим сейчас?"),
            "Сейчас активен профиль: Саша. Режим: детский.",
        )
        say(self.pm, "переключи на Вику")
        self.assertEqual(
            say(self.pm, "подскажи какой профиль сейчас"),
            "Сейчас активен профиль: Вика. Режим: детский.",
        )

    def test_switch_by_child_name(self):
        self.assertIn("Саша", say(self.pm, "включи режим Саши"))
        self.assertEqual(self.pm.current("d1").slot, "child2")
        self.assertIn("Вика", say(self.pm, "переключи на Вику"))
        self.assertEqual(self.pm.current("d1").slot, "child1")

    def test_legacy_guest_phrase_still_switches_to_guest(self):
        self.assertIn("гост", say(self.pm, "я гость"))
        self.assertEqual(self.pm.current("d1").slot, "guest")

    def test_adult_requires_pin_for_both_legacy_and_new_phrases(self):
        for phrase in ("взрослый режим", "я взрослый"):
            self.assertIn("PIN", say(self.pm, phrase))
            self.assertEqual(self.pm.current("d1").role, "guest")
            self.assertIn("Готово", say(self.pm, "один два три четыре"))
            self.assertEqual(self.pm.current("d1").slot, "adult1")
            # Сбрасываемся в гостевой профиль перед проверкой второй формулировки.
            say(self.pm, "выключи взрослый режим")

    def test_wrong_pin_and_lockout(self):
        say(self.pm, "взрослый режим")
        self.assertIn("Неверный", say(self.pm, "1111"))
        self.assertIn("Неверный", say(self.pm, "2222"))
        self.assertIn("пять минут", say(self.pm, "3333"))
        self.assertEqual(self.pm.current("d1").role, "guest")
        self.assertIn("Слишком много", say(self.pm, "взрослый режим"))
        self.t[0] += 301
        self.assertIn("PIN", say(self.pm, "взрослый режим"))

    def test_adult_expires_and_sliding_window(self):
        say(self.pm, "взрослый режим"); say(self.pm, "1234")
        self.t[0] += 20 * 60
        self.assertEqual(self.pm.current("d1").role, "adult")
        self.t[0] += 20 * 60
        self.assertEqual(self.pm.current("d1").role, "adult")
        self.t[0] += 31 * 60
        self.assertEqual(self.pm.current("d1").role, "guest")

    def test_child_back_to_adult_needs_pin(self):
        say(self.pm, "взрослый режим"); say(self.pm, "1234")
        say(self.pm, "детский режим Вики")
        self.assertEqual(self.pm.current("d1").role, "child")
        self.assertIn("PIN", say(self.pm, "взрослый режим"))

    def test_cancel_and_non_pin_utterance(self):
        say(self.pm, "взрослый режим")
        self.assertIn("остаёмся", say(self.pm, "отмена"))
        say(self.pm, "взрослый режим")
        self.assertIsNone(say(self.pm, "расскажи анекдот"))
        self.assertIn("Неверный", say(self.pm, "взрослый режим") and say(self.pm, "9999"))

    def test_no_pin_configured(self):
        pm = ProfileManager(make_settings(adult_pin=""), clock=lambda: 0.0)
        self.assertIn("не настроен", say(pm, "взрослый режим"))

    def test_devices_isolated(self):
        say(self.pm, "детский режим Вики", "a")
        self.assertEqual(self.pm.current("b").role, "guest")

    def test_exit(self):
        say(self.pm, "взрослый режим"); say(self.pm, "1234")
        self.assertIn("Вышли", say(self.pm, "выключи взрослый режим"))
        self.assertEqual(self.pm.current("d1").role, "guest")


if __name__ == "__main__":
    unittest.main()
