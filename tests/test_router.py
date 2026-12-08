import unittest

from app.core.router import parse_intent
from app.core.text import extract_digits, looks_secret


class RouterTests(unittest.TestCase):
    def test_profile_switch(self):
        self.assertEqual(parse_intent("Включи детский режим").target, "child1")
        self.assertEqual(parse_intent("включи детский режим второго ребёнка").target, "child2")
        self.assertEqual(parse_intent("режим ребёнка 2").target, "child2")
        self.assertEqual(parse_intent("режим гостя").target, "guest")
        self.assertEqual(parse_intent("взрослый режим").target, "adult1")
        self.assertEqual(parse_intent("включи взрослый режим два").target, "adult2")
        self.assertEqual(parse_intent("я ребёнок").target, "child1")
        self.assertEqual(parse_intent("выключи взрослый режим").kind, "exit")
        self.assertEqual(parse_intent("какой сейчас режим?").kind, "status")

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
