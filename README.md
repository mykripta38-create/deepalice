# Home AI Core — этап 2

Вебхук Яндекс Диалогов → DeepSeek. Маршрут `POST /` и формат ответа не изменились,
стартовая команда на Render прежняя: `uvicorn main:app --host 0.0.0.0 --port $PORT`.

## Что нового
- таймаут: Алисе отвечаем за ≤ 2,4 с; если DeepSeek медленнее, он дорабатывает в фоне,
  а Алиса просит сказать «ответ» (готовый ответ отдаётся на следующей реплике);
- приветствие на пустую реплику, `ping` → `pong`;
- ошибки DeepSeek не дают 500, Алиса говорит понятную фразу;
- голосовой системный промпт, `max_tokens`, очистка markdown, обрезка до 1000 символов;
- `GET/HEAD /` и `GET /health` (для аптайм-робота и Render);
- настройки через переменные окружения (см. `.env.example`).

## Развёртывание (PowerShell, из папки репозитория deepalice)
```powershell
# 0. Точка отката: текущая рабочая версия
git tag v0-working
git push origin v0-working

# 1. Удалите старые файлы и скопируйте новые из архива
Remove-Item app.py, main.py -ErrorAction SilentlyContinue
# затем скопируйте в корень репозитория всё содержимое архива (с заменой)

# 2. Коммит и деплой (Render задеплоит автоматически)
git add -A
git commit -m "Stage 2: Home AI Core skeleton, timeouts, error handling"
git push
```
Переменные окружения Render (Environment): `DEEPSEEK_API_KEY` (уже есть),
`DEEPSEEK_MODEL=deepseek-flash`, `DEEPSEEK_THINKING=disabled`.

Проверка после деплоя: откройте `https://<ваш-сервис>.onrender.com/health`
— должно быть `{"status":"ok","ai_configured":true}`. Затем скажите навыку любую фразу.

## Откат
Render → сервис → Events/Deploys → предыдущий деплой → Rollback, либо
`git revert HEAD && git push`, либо деплой тега `v0-working`.

## Тесты
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python -m pytest -v
```
