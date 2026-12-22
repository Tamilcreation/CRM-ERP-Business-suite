"""Generic guard verifying every mutating/audited HTTP route commits (or is allow-listed).

Follows Phase 3D-1 live QA P0 defect (`c2b5d0a`): `get_db_session()` does not auto-commit.
Recursively traverses FastAPI `_IncludedRouter` wrappers so all `/api/v1/*` routes are inspected,
and asserts >= 200 routes were actually discovered (preventing silent 0-route false passes).
"""

from __future__ import annotations

import ast
import inspect
import textwrap
from pathlib import Path
from typing import Any

from app.main import create_app
from fastapi.routing import APIRoute

_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# Explicit allow-list (key = (method, route path), value = concise reason).
# Currently EMPTY: every real mutating and audit-writing route explicitly commits!
_NON_COMMITTING_ALLOWLIST: dict[tuple[str, str], str] = {}


def _walk_api_routes(routes: list[Any], prefix: str = "") -> list[tuple[str, APIRoute]]:
    out: list[tuple[str, APIRoute]] = []
    for route in routes:
        if isinstance(route, APIRoute):
            out.append((prefix + route.path, route))
        elif hasattr(route, "original_router"):
            ctx_prefix = getattr(getattr(route, "include_context", None), "prefix", "") or ""
            out.extend(_walk_api_routes(route.original_router.routes, prefix + ctx_prefix))
    return out


def _source_flags(source: str) -> tuple[bool, bool]:
    try:
        tree = ast.parse(textwrap.dedent(source))
    except SyntaxError:
        return False, False
    calls_audit = "record_audit_event" in source
    calls_commit = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "commit":
                calls_commit = True
    return calls_audit, calls_commit


def _endpoint_audit_and_commit(
    endpoint: object, seen: set[object] | None = None
) -> tuple[bool, bool]:
    if seen is None:
        seen = set()
    if endpoint in seen:
        return False, False
    seen.add(endpoint)
    try:
        ep_source = inspect.getsource(endpoint)  # type: ignore[arg-type]
    except (OSError, TypeError):
        return False, False
    calls_audit, calls_commit = _source_flags(ep_source)
    mod = inspect.getmodule(endpoint)
    if mod is None:
        return calls_audit, calls_commit
    try:
        tree = ast.parse(textwrap.dedent(ep_source))
    except SyntaxError:
        return calls_audit, calls_commit
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            target = getattr(mod, node.func.id, None)
            if target is None or not callable(target):
                continue
            target_mod = getattr(target, "__module__", "")
            if not target_mod.startswith("app.modules."):
                continue
            sub_audit, sub_commit = _endpoint_audit_and_commit(target, seen)
            calls_audit = calls_audit or sub_audit
            calls_commit = calls_commit or sub_commit
    return calls_audit, calls_commit


def test_every_mutating_and_audited_route_commits_or_is_allowlisted() -> None:
    app = create_app()
    all_routes = _walk_api_routes(app.routes)
    assert len(all_routes) >= 200, (
        f"Expected >= 200 real FastAPI routes (including nested _IncludedRouter), "
        f"found only {len(all_routes)}"
    )

    missing: list[str] = []
    for full_path, route in all_routes:
        if not full_path.startswith("/api/v1/"):
            continue
        sig = inspect.signature(route.endpoint)
        has_db = any(name in ("session", "db") for name in sig.parameters)
        if not has_db:
            continue
        methods = route.methods or set()
        mutating = methods & _MUTATING_METHODS
        calls_audit, calls_commit = _endpoint_audit_and_commit(route.endpoint)

        if mutating:
            for method in sorted(mutating):
                if (method, full_path) in _NON_COMMITTING_ALLOWLIST:
                    continue
                if not calls_commit:
                    src_file = inspect.getsourcefile(route.endpoint) or "unknown"
                    missing.append(
                        f"{method} {full_path} ({Path(src_file).name}:{route.endpoint.__name__})"
                    )
        elif "GET" in methods and (calls_audit or "export" in full_path):
            if ("GET", full_path) in _NON_COMMITTING_ALLOWLIST:
                continue
            if not calls_commit:
                src_file = inspect.getsourcefile(route.endpoint) or "unknown"
                missing.append(
                    f"GET {full_path} ({Path(src_file).name}:{route.endpoint.__name__})"
                )

    assert not missing, (
        "Mutating or audit-writing HTTP routes missing explicit session.commit():\n"
        + "\n".join(f"  - {item}" for item in missing)
    )


def test_detector_flags_route_without_commit() -> None:
    """Prove the AST guard fails when a mutating route omits session.commit()."""

    async def _uncommitted_handler(session: object) -> dict[str, bool]:
        _ = session
        return {"ok": True}

    assert _endpoint_audit_and_commit(_uncommitted_handler)[1] is False

    async def _committed_handler(session: object) -> dict[str, bool]:
        await session.commit()  # type: ignore[attr-defined]
        return {"ok": True}

    assert _endpoint_audit_and_commit(_committed_handler)[1] is True


def test_allowlist_entries_match_real_routes() -> None:
    """Prevent stale phantom routes in _NON_COMMITTING_ALLOWLIST."""
    app = create_app()
    registered = {
        (method, full_path)
        for full_path, route in _walk_api_routes(app.routes)
        for method in (route.methods or set())
    }
    stale = [pair for pair in _NON_COMMITTING_ALLOWLIST if pair not in registered]
    assert not stale, f"Stale allow-list entries not registered on FastAPI app: {stale}"
