"""Windows-compatible uvicorn runner for Business Suite FastAPI backend.

On Windows with Python 3.12+, the default ProactorEventLoop is incompatible
with psycopg's async PostgreSQL driver. This wrapper forces the
SelectorEventLoopPolicy before starting uvicorn.
"""

from app.core.windows_loop import configure_windows_event_loop

configure_windows_event_loop()

import uvicorn  # noqa: E402

from app.core.config import get_settings  # noqa: E402

if __name__ == "__main__":
    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host=settings.BACKEND_HOST,
        port=settings.BACKEND_PORT,
        reload=settings.BACKEND_RELOAD,
        loop="asyncio",
    )
