import unittest

from app.core.router import parse_intent
from app.core.text import extract_digits, looks_secret


class RouterTests(unittest.TestCase):
    def test_profile_switch(self):
        self.assertEqual(parse_intent("Включи детский режим").target, "child_unspecified")
        self.assertEqual(parse_intent("я ребёнок").target, "child_unspecified")
        for phrase in (
            "включи детский режим второго ребёнка",
            "включи режим второго ребенка",
            "режим ребёнка 2",
            "включи режим Саши",
            "переключи на Сашу",
        ):
            self.assertEqual(parse_intent(phrase).target, "child2", phrase)
        for phrase in (
            "включи детский режим первого ребёнка",
            "включи режим первого ребенка",
            "включи режим Вики",
            "переключи на Вику",
            "включи детский режим первого ребёнка",
            "я Вика",
        ):
            self.assertEqual(parse_intent(phrase).target, "child1", phrase)
        self.assertEqual(parse_intent("режим гостя").target, "guest")
        self.assertEqual(parse_intent("я гость").target, "guest")
        self.assertEqual(parse_intent("взрослый режим").target, "adult1")
        self.assertEqual(parse_intent("я взрослый").target, "adult1")
        self.assertEqual(parse_intent("включи взрослый режим два").target, "adult2")
        self.assertEqual(parse_intent("выключи взрослый режим").kind, "exit")

    def test_status_voice_variants(self):
        for phrase in (
            "какой режим",
            "Алиса, какой режим?",
            "скажи, какой сейчас режим",
            "подскажи какой профиль сейчас",
            "какой режим включен сейчас",
            "в каком режиме я сейчас",
        ):
            intent = parse_intent(phrase)
            self.assertIsNotNone(intent, phrase)
            self.assertEqual(intent.kind, "status", phrase)
        self.assertIsNone(parse_intent("какой режим лучше для стирки"))

    def test_long_sentences_not_switch(self):
        self.assertIsNone(parse_intent("в каком режиме лучше стирать детское бельё в машинке"))

    def test_remember(self):
        i = parse_intent("Запомни, что Миша любит динозавров")
        self.assertEqual((i.kind, i.scope, i.text), ("remember", "personal", "Миша любит динозавров"))
        i = parse_intent("запомни для семьи что в субботу бассейн")
        self.assertEqual((i.scope, i.text), ("family", "в субботу бассейн"))
        self.assertEqual(parse_intent("запомни").text, "")

    def test_list_forget_toggle(self):
        self.assertEqual(parse_intent("что ты помнишь о семье").scope, "family")
        self.assertEqual(parse_intent("что ты помнишь").scope, "personal")
        self.assertEqual(parse_intent("забудь про динозавров").text, "про динозавров")
        i = parse_intent("не запоминай семейное")
        self.assertEqual((i.kind, i.scope, i.enabled), ("toggle", "family", False))
        self.assertTrue(parse_intent("запоминай личное").enabled)

    def test_plain_question(self):
        self.assertIsNone(parse_intent("сколько будет дважды два"))
        self.assertIsNone(parse_intent("запомнить ли это"))

    def test_digits_and_secrets(self):
        self.assertEqual(extract_digits("один два 3 четыре"), "1234")
        self.assertEqual(extract_digits("привет"), "")
        self.assertTrue(looks_secret("мой пароль от почты qwerty"))
        self.assertTrue(looks_secret("карта 4276 1234 5678 9012"))
        self.assertTrue(looks_secret("ключ sk-abcdefghijklmnop1234"))
        self.assertTrue(looks_secret("секретный код от сейфа 55"))
        self.assertFalse(looks_secret("Миша любит динозавров"))
        self.assertFalse(looks_secret("секретный подарок маме"))


if __name__ == "__main__":
    unittest.main()
