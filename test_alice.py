import unittest

from app.alice.responses import build_response, clean_for_voice, truncate
from app.alice.validators import get_utterance, is_new_session, is_ping, is_valid_request


def make_body(text="привет", new=False, skill_id="skill-1"):
    return {
        "version": "1.0",
        "session": {"session_id": "s1", "message_id": 1, "user_id": "u1", "new": new, "skill_id": skill_id},
        "request": {"type": "SimpleUtterance", "original_utterance": text, "command": text},
    }


class ValidatorTests(unittest.TestCase):
    def test_valid(self):
        self.assertTrue(is_valid_request(make_body()))

    def test_invalid_shapes(self):
        for bad in (None, [], {}, {"version": "1.0"}, {"version": "1.0", "session": {}, "request": {}}):
            self.assertFalse(is_valid_request(bad))

    def test_skill_filter(self):
        self.assertTrue(is_valid_request(make_body(skill_id="a"), "a"))
        self.assertFalse(is_valid_request(make_body(skill_id="b"), "a"))

    def test_helpers(self):
        self.assertEqual(get_utterance(make_body("  Привет ")), "Привет")
        self.assertEqual(get_utterance({"request": {}}), "")
        self.assertTrue(is_new_session(make_body(new=True)))
        self.assertTrue(is_ping("PING"))
        self.assertFalse(is_ping("пинг"))


class ResponseTests(unittest.TestCase):
    def test_format_matches_old_contract(self):
        body = make_body()
        resp = build_response(body, "Ответ")
        self.assertEqual(resp["version"], "1.0")
        self.assertIs(resp["session"], body["session"])
        self.assertEqual(resp["response"], {"text": "Ответ", "end_session": False})

    def test_clean_markdown(self):
        self.assertEqual(clean_for_voice("**Да**, `код`\n- пункт\n\n# Заголовок"), "Да, код пункт Заголовок")

    def test_truncate_sentence_boundary(self):
        text = ("Первое предложение. " * 80).strip()
        out = truncate(text, 1000)
        self.assertLessEqual(len(out), 1000)
        self.assertTrue(out.endswith("."))

    def test_truncate_no_spaces(self):
        self.assertLessEqual(len(truncate("а" * 3000, 1000)), 1003)

    def test_empty_text_fallback(self):
        self.assertTrue(build_response(make_body(), "   ")["response"]["text"])


if __name__ == "__main__":
    unittest.main()
