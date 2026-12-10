"""Windows asyncio event-loop policy helper for psycopg v3 async compatibility."""

import asyncio
import sys


def configure_windows_event_loop() -> None:
    """Force WindowsSelectorEventLoopPolicy on win32 before psycopg async I/O."""
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
