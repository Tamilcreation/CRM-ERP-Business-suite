"""Canonical RBAC permission catalog following `<module>:<resource>:<action>`."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PermissionSpec:
    """Immutable definition for a system permission."""

    code: str
    module: str
    resource: str
    action: str
    description: str


PHASE1_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "organizations:organization:read",
        "organizations",
        "organization",
        "read",
        "View organization profile and status.",
    ),
    PermissionSpec(
        "organizations:organization:update",
        "organizations",
        "organization",
        "update",
        "Update organization metadata and lifecycle status.",
    ),
    PermissionSpec(
        "organizations:settings:read",
        "organizations",
        "settings",
        "read",
        "View organization configuration and feature settings.",
    ),
    PermissionSpec(
        "organizations:settings:update",
        "organizations",
        "settings",
        "update",
        "Modify organization configuration and feature settings.",
    ),
    PermissionSpec(
        "organizations:branches:read",
        "organizations",
        "branches",
        "read",
        "List and view organization branches.",
    ),
    PermissionSpec(
        "organizations:branches:manage",
        "organizations",
        "branches",
        "manage",
        "Create and update organization branches.",
    ),
    PermissionSpec(
        "users:membership:read",
        "users",
        "membership",
        "read",
        "View organization members and their membership statuses.",
    ),
    PermissionSpec(
        "users:membership:manage",
        "users",
        "membership",
        "manage",
        "Activate, suspend, or revoke organization memberships.",
    ),
    PermissionSpec(
        "users:invitation:read",
        "users",
        "invitation",
        "read",
        "View pending and historical organization invitations.",
    ),
    PermissionSpec(
        "users:invitation:create",
        "users",
        "invitation",
        "create",
        "Send new invitations to join the organization.",
    ),
    PermissionSpec(
        "users:invitation:manage",
        "users",
        "invitation",
        "manage",
        "Revoke pending organization invitations.",
    ),
    PermissionSpec(
        "rbac:role:read",
        "rbac",
        "role",
        "read",
        "View tenant roles and their permission sets.",
    ),
    PermissionSpec(
        "rbac:role:manage",
        "rbac",
        "role",
        "manage",
        "Create and update tenant roles and role permissions.",
    ),
    PermissionSpec(
        "rbac:assignment:manage",
        "rbac",
        "assignment",
        "manage",
        "Assign and unassign roles on organization memberships.",
    ),
    PermissionSpec(
        "audit:log:read",
        "audit",
        "log",
        "read",
        "Read tenant-scoped immutable audit log records.",
    ),
)

ORG_ADMIN_PERMISSION_CODES: tuple[str, ...] = tuple(p.code for p in PHASE1_PERMISSIONS)

ORG_MEMBER_PERMISSION_CODES: tuple[str, ...] = (
    "organizations:organization:read",
    "organizations:settings:read",
    "organizations:branches:read",
    "users:membership:read",
    "rbac:role:read",
)
