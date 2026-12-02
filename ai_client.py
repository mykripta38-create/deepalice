"""Клиент DeepSeek: таймауты, ошибки, логирование. Ключ в логи не попадает."""
import logging

import httpx

from app.core.errors import AIError
from app.core.settings import Settings

logger = logging.getLogger(__name__)


class DeepSeekClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None):
        self.settings = settings
        self._http = http or httpx.AsyncClient(timeout=settings.ai_timeout)

    async def ask(self, user_text: str) -> str:
        s = self.settings
        if not s.deepseek_api_key:
            raise AIError("DEEPSEEK_API_KEY не задан")

        payload: dict = {
            "model": s.deepseek_model,
            "messages": [
                {"role": "system", "content": s.system_prompt},
                {"role": "user", "content": user_text},
            ],
            "max_tokens": s.max_tokens,
            "temperature": s.temperature,
        }
        if s.deepseek_thinking:
            payload["thinking"] = {"type": s.deepseek_thinking}

        try:
            resp = await self._http.post(
                f"{s.deepseek_base_url}/chat/completions",
                headers={"Authorization": f"Bearer {s.deepseek_api_key}"},
                json=payload,
            )
        except httpx.TimeoutException as exc:
            raise AIError("таймаут DeepSeek") from exc
        except httpx.HTTPError as exc:
            raise AIError(f"сетевая ошибка DeepSeek: {type(exc).__name__}") from exc

        if resp.status_code >= 400:
            logger.error("DeepSeek HTTP %s: %s", resp.status_code, resp.text[:300])
            raise AIError(f"DeepSeek вернул HTTP {resp.status_code}")

        try:
            content = resp.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise AIError("неожиданный формат ответа DeepSeek") from exc

        if not isinstance(content, str) or not content.strip():
            raise AIError("пустой ответ DeepSeek")
        return content

    async def aclose(self) -> None:
        await self._http.aclose()
