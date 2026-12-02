"""Интеграционные тесты вебхука. Запускаются, если установлены fastapi и httpx."""
import importlib.util
import unittest

HAVE_DEPS = all(importlib.util.find_spec(m) for m in ("fastapi", "httpx"))


@unittest.skipUnless(HAVE_DEPS, "нужны fastapi и httpx (pip install -r requirements-dev.txt)")
class WebhookTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient

        from app.core.orchestrator import Orchestrator
        from app.main import app
        from tests.test_orchestrator import FakeAI, make_settings

        self.cm = TestClient(app)
        self.client = self.cm.__enter__()
        settings = make_settings(reply_budget=1.0)
        app.state.settings = settings
        app.state.orchestrator = Orchestrator(FakeAI("Привет, это тест"), settings)

    def tearDown(self):
        self.cm.__exit__(None, None, None)

    def test_post_root_contract(self):
        from tests.test_alice import make_body

        body = make_body("привет")
        r = self.client.post("/", json=body)
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["version"], "1.0")
        self.assertEqual(data["session"], body["session"])
        self.assertEqual(data["response"], {"text": "Привет, это тест", "end_session": False})

    def test_bad_json_and_shape(self):
        self.assertEqual(self.client.post("/", content=b"not json").status_code, 400)
        self.assertEqual(self.client.post("/", json={"a": 1}).status_code, 400)

    def test_health_and_uptime_robot(self):
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.head("/").status_code, 200)


if __name__ == "__main__":
    unittest.main()
