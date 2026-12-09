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
        self.assertIsNone(parse_intent("Включи мультики для Саши"))
        self.assertEqual(parse_intent("Включи режим Саши").target, "child2")
        self.assertEqual(parse_intent("переключи на Сашу").target, "child2")
        # Сохраняем короткие явные команды переключения, не принимая бытовые просьбы.
        self.assertEqual(parse_intent("Включи Сашу").target, "child2")
        self.assertEqual(parse_intent("Включи Вику").target, "child1")
        self.assertEqual(parse_intent("Переключи Сашу").target, "child2")

    def test_remember(self):
        i = parse_intent("Запомни, что Миша любит динозавров")
        self.assertEqual((i.kind, i.scope, i.text), ("remember", "personal", "Миша любит динозавров"))
        i = parse_intent("Запомни: я люблю чай")
        self.assertEqual((i.kind, i.scope, i.text), ("remember", "personal", "я люблю чай"))
        self.assertEqual(parse_intent("запомни").text, "")

        family_cases = (
            ("запомни для семьи что в субботу бассейн", "в субботу бассейн"),
            ("запомни и для всей семьи: в понедельник лезем на стол", "в понедельник лезем на стол"),
            ("запомни для семейной памяти: в четверг гараж", "в четверг гараж"),
            ("запиши в семейную память: в пятницу бассейн", "в пятницу бассейн"),
            ("запиши в память для всей семьи: в воскресенье прогулка", "в воскресенье прогулка"),
            ("сохрани в память для всей семьи: поездка в музей", "поездка в музей"),
            ("сохрани для семейной памяти поездка в музей", "поездка в музей"),
            ("добавь в память для всей семьи: в субботу прогулка", "в субботу прогулка"),
            ("Алиса, пожалуйста, запомни для всей семьи: завтра семейный ужин", "завтра семейный ужин"),
            ("Запомни для всей семьи: в воскресенье мы идём гулять", "в воскресенье мы идём гулять"),
            ("запомни для нашей семьи ужин в семь", "ужин в семь"),
            ("запомни на всю семью завтра гости", "завтра гости"),
            ("запомни про семью: ужин в 7", "ужин в 7"),
            ("запомни в семье каникулы в июне", "каникулы в июне"),
            ("запомни в семейную память поездка к бабушке", "поездка к бабушке"),
            ("запомни семейное правило: обувь в прихожей", "правило: обувь в прихожей"),
        )
        for phrase, expected_text in family_cases:
            intent = parse_intent(phrase)
            self.assertIsNotNone(intent, phrase)
            self.assertEqual(intent.kind, "remember", phrase)
            self.assertEqual(intent.scope, "family", phrase)
            self.assertEqual(intent.text, expected_text, phrase)

        personal = parse_intent("Запомни: у семьи Ивановых синяя машина")
        self.assertEqual(personal.scope, "personal")
        self.assertEqual(personal.text, "у семьи Ивановых синяя машина")

        i = parse_intent("Запомни для всей семьи: Саша хочет включить мультики")
        self.assertEqual((i.kind, i.scope, i.text), ("remember", "family", "Саша хочет включить мультики"))
        i = parse_intent("Запомни: Вика попросила включить мультики")
        self.assertEqual((i.kind, i.scope, i.text), ("remember", "personal", "Вика попросила включить мультики"))
        i = parse_intent("Запомни для всей семьи — гулять в воскресенье")
        self.assertEqual((i.scope, i.text), ("family", "гулять в воскресенье"))
        i = parse_intent("Запомни для всей семьи")
        self.assertEqual((i.scope, i.text), ("family", ""))
        i = parse_intent("«Запомни» для всей семьи: прогулка")
        self.assertEqual((i.scope, i.text), ("family", "прогулка"))

    def test_list_forget_toggle(self):
        self.assertEqual(parse_intent("что ты помнишь о семье").scope, "family")
        self.assertEqual(parse_intent("Что ты помнишь о нашей семье?").scope, "family")
        self.assertEqual(parse_intent("Что ты помнишь обо мне?").scope, "personal")
        self.assertEqual(parse_intent("Что ты знаешь про меня?").scope, "personal")
        self.assertEqual(parse_intent("что ты помнишь").scope, "all")
        self.assertEqual(parse_intent("«Что ты помнишь?»").scope, "all")
        self.assertEqual(parse_intent("забудь про динозавров").text, "про динозавров")
        i = parse_intent("не запоминай семейное")
        self.assertEqual((i.kind, i.scope, i.enabled), ("toggle", "family", False))
        self.assertTrue(parse_intent("запоминай личное").enabled)

    def test_plain_question(self):
        self.assertIsNone(parse_intent("сколько будет дважды два"))
        self.assertIsNone(parse_intent("запомнить ли это"))
        self.assertIsNone(parse_intent("запомнить это позже"))
        self.assertIsNone(parse_intent("записать ли это"))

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
