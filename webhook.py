"""Вебхук Яндекс Диалогов. Маршрут POST / сохранён."""
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.alice.responses import build_response
from app.alice.validators import is_valid_request

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/")
async def alice_webhook(request: Request):
    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({"error": "invalid json"}, status_code=400)

    state = request.app.state
    if not is_valid_request(body, state.settings.allowed_skill_id):
        logger.warning("Отклонён некорректный запрос к вебхуку")
        return JSONResponse({"error": "invalid request"}, status_code=400)

    text, end_session = await state.orchestrator.handle(body)
    return build_response(body, text, end_session)
