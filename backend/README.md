# Backend Application

Python + FastAPI modular monolith for **Business Suite**.

## Windows Local Setup (PowerShell)

On Windows with Python 3.12+, `psycopg` async cannot run on the default `ProactorEventLoop`, so use `python run_server.py` (which configures `WindowsSelectorEventLoopPolicy`) instead of calling `uvicorn` directly.

```powershell
# From repository root (once):
Copy-Item .env.example .env

# In backend/:
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
alembic upgrade head
python run_server.py
```

In a second PowerShell window, start the Next.js frontend:

```powershell
cd frontend
npm install
npm run dev
```

## Configuration

`run_server.py` reads `BACKEND_HOST` (default `127.0.0.1`), `BACKEND_PORT` (default `8000`), and `BACKEND_RELOAD` (default `false`) from `.env` or environment variables via `app.core.config.get_settings()`.

## Quality Checks

```powershell
python -m ruff check app tests migrations
python -m mypy app
python -m pytest -v
python -m alembic history
```
