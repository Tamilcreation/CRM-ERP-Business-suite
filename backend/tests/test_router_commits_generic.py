"""Generic guard verifying every mutating HTTP route commits (or is explicitly allow-listed).

Follows Phase 3D-1 live QA P0 defect (`c2b5d0a`): `get_db_session()` does not auto-commit.
This AST check inspects the endpoint function AND any imported service functions called by it.
"""

from __future__ import annotations

import ast
import inspect
import textwrap
from pathlib import Path

from app.main import create_app
from fastapi.routing import APIRoute

_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# Explicit allow-list for mutating routes that intentionally do not commit a DB session
# inside the handler or service (key = (method, route path), value = concise reason).
_NON_COMMITTING_ALLOWLIST: dict[tuple[str, str], str] = {}


def _source_calls_commit(source: str) -> bool:
    try:
        tree = ast.parse(textwrap.dedent(source))
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "commit":
                return True
    return False


def _endpoint_or_direct_services_commit(endpoint: object) -> bool:
    try:
        ep_source = inspect.getsource(endpoint)  # type: ignore[arg-type]
    except (OSError, TypeError):
        return False
    if _source_calls_commit(ep_source):
        return True

    # Follow direct module-level function calls imported from `app.modules.*`
    mod = inspect.getmodule(endpoint)
    if mod is None:
        return False
    try:
        tree = ast.parse(textwrap.dedent(ep_source))
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            target = getattr(mod, node.func.id, None)
            if target is None or not callable(target):
                continue
            target_mod = getattr(target, "__module__", "")
            if not target_mod.startswith("app.modules."):
                continue
            try:
                if _source_calls_commit(inspect.getsource(target)):
                    return True
            except (OSError, TypeError):
                continue
    return False


def test_every_mutating_route_commits_or_is_allowlisted() -> None:
    app = create_app()
    missing: list[str] = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        if not route.path.startswith("/api/v1/"):
            continue
        mutating = (route.methods or set()) & _MUTATING_METHODS
        if not mutating:
            continue
        # Only inspect routes that inject a DB session (`session` or `db`)
        sig = inspect.signature(route.endpoint)
        has_db = any(name in ("session", "db") for name in sig.parameters)
        if not has_db:
            continue
        for method in sorted(mutating):
            if (method, route.path) in _NON_COMMITTING_ALLOWLIST:
                continue
            if not _endpoint_or_direct_services_commit(route.endpoint):
                src_file = inspect.getsourcefile(route.endpoint) or "unknown"
                missing.append(
                    f"{method} {route.path} ({Path(src_file).name}:{route.endpoint.__name__})"
                )

    assert not missing, (
        "Mutating HTTP routes missing explicit session.commit() in endpoint or direct service:\n"
        + "\n".join(f"  - {item}" for item in missing)
    )


def test_detector_flags_route_without_commit() -> None:
    """Prove the AST guard fails when a mutating route omits session.commit()."""

    async def _uncommitted_handler(session: object) -> dict[str, bool]:
        _ = session
        return {"ok": True}

    assert _endpoint_or_direct_services_commit(_uncommitted_handler) is False

    async def _committed_handler(session: object) -> dict[str, bool]:
        await session.commit()  # type: ignore[attr-defined]
        return {"ok": True}

    assert _endpoint_or_direct_services_commit(_committed_handler) is True


def test_allowlist_entries_match_real_routes() -> None:
    """Prevent stale phantom routes in _NON_COMMITTING_ALLOWLIST."""
    app = create_app()
    registered = {
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in (route.methods or set())
    }
    stale = [pair for pair in _NON_COMMITTING_ALLOWLIST if pair not in registered]
    assert not stale, f"Stale allow-list entries not registered on FastAPI app: {stale}"

