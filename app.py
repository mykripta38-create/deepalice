import os
import logging
from fastapi import FastAPI, Request
from pydantic import BaseModel
from openai import OpenAI

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI()

# Инициализация клиента DeepSeek
# Ключ берется из переменных окружения Infrlo
api_key = os.environ.get("DEEPSEEK_API_KEY")
client = OpenAI(
    api_key=api_key,
    base_url="https://api.deepseek.com"
)

class AliceRequest(BaseModel):
    version: str
    session: dict
    request: dict

@app.post("/")
async def alice_webhook(request: AliceRequest):
    try:
        # Получаем текст запроса от пользователя
        user_text = request.request.get("original_utterance", "")
        
        # Если это первое приветствие от Алисы
        if request.request.get("type") == "SimpleUtterance" and not user_text:
            return {
                "version": request.version,
                "session": request.session,
                "response": {
                    "text": "Привет! Я подключен к DeepSeek. Спроси меня о чем-нибудь.",
                    "end_session": False
                }
            }

        # Запрос к API DeepSeek
        response = client.chat.completions.create(
            model="deepseek-chat", # или deepseek-flash для новой модели
            messages=[
                {"role": "system", "content": "Ты голосовой ассистент. Отвечай ОЧЕНЬ кратко (не более 3-4 предложений). Твой ответ будет озвучен, поэтому не используй списки и форматирование. Отвечай на русском."},
                {"role": "user", "content": user_text}
            ],
            max_tokens=250,
            temperature=0.7
        )
        
        # Извлекаем ответ
        answer = response.choices[0].message.content
if len(answer) > 1000:
    # Обрезаем до последнего пробела или точки
    answer = answer[:1000].rsplit(' ', 1)[0] + "..."

        # Формируем ответ для Алисы
        return {
            "version": request.version,
            "session": request.session,
            "response": {
                "text": answer,
                "end_session": False
            }
        }

    except Exception as e:
        logger.error(f"Ошибка: {e}")
        return {
            "version": request.version,
            "session": request.session,
            "response": {
                "text": "Извините, произошла ошибка при обработке запроса.",
                "end_session": False
            }
        }
