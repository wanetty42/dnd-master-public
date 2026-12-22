# D&D Master

Небольшой веб-проект для одиночных кампаний по D&D 5e: персонаж, личный мастер
и чат с ним. Броски, сложность, урон, бой, отдых и прочую механику считает backend
на Python, LLM отвечает за текст и описания последствий. Правила и данные берутся
из SRD 5.2.1.

## Что есть

- регистрация и вход, cookie-сессии;
- создание персонажа по правилам SRD: вид, класс, предыстория, черты, снаряжение;
- лист персонажа, заклинания, атаки, инвентарь, ресурсы и состояния;
- кампании с вступлением, историей сообщений, памятью и состоянием сцены;
- серверные проверки, бой, инициатива, отдых, спасброски от смерти;
- каталоги заклинаний, предметов и монстров, поиск по SRD через pgvector.

Backend: Python 3.14, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 17 + pgvector.
Frontend: React 19, TypeScript, Vite. Общение с LLM идёт через
OpenAI-совместимый API (`/chat/completions`, `/embeddings`).

## Запуск

Проще всего на Windows:

```powershell
start.bat
```

Остановить: `start.bat stop`.

Вручную:

```powershell
cd backend
docker compose up -d db
uv sync
uv run alembic upgrade head
uv run python -m app.scripts.import_catalog
uv run uvicorn app.main:app --reload --port 8000 --loop app.core.loop:selector_loop_factory
```

```powershell
cd frontend
npm install
npm run dev
```

Перед запуском backend нужен файл `backend/.env` (он не коммитится). Минимум для
локальной Ollama:

```dotenv
DATABASE_URL=postgresql+psycopg://dnd:dnd@localhost:5433/dnd
LLM_BASE_URL=http://localhost:11434/v1
LLM_API_KEY=ollama
LLM_CHAT_MODEL=qwen3:14b
LLM_EMBEDDING_MODEL=qwen3-embedding-cpu
LLM_EMBEDDING_DIMENSIONS=1024
LLM_SYSTEM_SUFFIX=/no_think
LLM_DISABLE_THINKING=false
LLM_FREQUENCY_PENALTY=0.0
MODERATION_ENABLED=false
```

Для облачного провайдера поменяйте `LLM_BASE_URL`, ключ и модели. Остальные
настройки лежат в `backend/app/core/config.py`. После смены embedding-модели
корпус SRD надо пересчитать с `--reembed`.

## Тесты

```powershell
cd backend
uv run ruff check app tests
uv run pytest -q
```

```powershell
cd frontend
npm run lint
npm run build
```

Тесты ходят в отдельную БД `dnd_test`, ключ от LLM не нужен. API и Swagger —
`http://localhost:8000/docs`.

Данные SRD 5.2.1 (каталоги, правила, монстры) лежат в JSONL под CC BY 4.0,
атрибуция в самих файлах. Корпус для поиска в репозиторий не входит.
