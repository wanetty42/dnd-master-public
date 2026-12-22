# Backend

FastAPI-часть D&D Master: API, персонажи, кампании, каталоги и игровая механика.
Запуск и настройка описаны в корневом `README.md`.

Команды из этой папки:

```powershell
docker compose up -d db
uv sync
uv run alembic upgrade head
uv run python -m app.scripts.import_catalog
uv run uvicorn app.main:app --reload --port 8000 --loop app.core.loop:selector_loop_factory
```

Проверки:

```powershell
uv run ruff check app tests
uv run pytest -q
```

Нужен файл `.env`; набор переменных для локального запуска есть в корневом `README.md`.
