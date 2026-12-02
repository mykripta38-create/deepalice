"""Совместимость с Render: стартовая команда `uvicorn main:app` остаётся прежней.

Вся реальная логика теперь в пакете app/.
"""
from app.main import app  # noqa: F401
