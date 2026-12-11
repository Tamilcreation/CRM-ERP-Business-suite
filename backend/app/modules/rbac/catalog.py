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

CRM_2A_PERMISSIONS: tuple[PermissionSpec, ...] = (
    # Leads
    PermissionSpec("crm:leads:read", "crm", "leads", "read", "View own and unassigned CRM leads."),
    PermissionSpec("crm:leads:read_all", "crm", "leads", "read_all", "View all tenant CRM leads."),
    PermissionSpec("crm:leads:create", "crm", "leads", "create", "Create new CRM leads."),
    PermissionSpec("crm:leads:update", "crm", "leads", "update", "Update CRM leads."),
    PermissionSpec("crm:leads:delete", "crm", "leads", "delete", "Soft-delete CRM leads."),
    PermissionSpec("crm:leads:claim", "crm", "leads", "claim", "Claim unassigned CRM leads."),
    PermissionSpec(
        "crm:leads:assign", "crm", "leads", "assign", "Assign CRM leads to team members."
    ),
    PermissionSpec(
        "crm:leads:convert",
        "crm",
        "leads",
        "convert",
        "Convert qualified CRM leads into accounts and contacts.",
    ),
    PermissionSpec(
        "crm:leads:export", "crm", "leads", "export", "Export visible CRM leads to CSV."
    ),
    # Accounts
    PermissionSpec("crm:accounts:read", "crm", "accounts", "read", "View owned CRM accounts."),
    PermissionSpec(
        "crm:accounts:read_all", "crm", "accounts", "read_all", "View all tenant CRM accounts."
    ),
    PermissionSpec("crm:accounts:create", "crm", "accounts", "create", "Create CRM accounts."),
    PermissionSpec("crm:accounts:update", "crm", "accounts", "update", "Update CRM accounts."),
    PermissionSpec("crm:accounts:delete", "crm", "accounts", "delete", "Soft-delete CRM accounts."),
    PermissionSpec(
        "crm:accounts:assign", "crm", "accounts", "assign", "Reassign CRM account ownership."
    ),
    # Contacts
    PermissionSpec("crm:contacts:read", "crm", "contacts", "read", "View owned CRM contacts."),
    PermissionSpec(
        "crm:contacts:read_all", "crm", "contacts", "read_all", "View all tenant CRM contacts."
    ),
    PermissionSpec("crm:contacts:create", "crm", "contacts", "create", "Create CRM contacts."),
    PermissionSpec("crm:contacts:update", "crm", "contacts", "update", "Update CRM contacts."),
    PermissionSpec("crm:contacts:delete", "crm", "contacts", "delete", "Soft-delete CRM contacts."),
    # Lead sources & tags
    PermissionSpec(
        "crm:lead_sources:manage",
        "crm",
        "lead_sources",
        "manage",
        "Create, update, and archive CRM lead sources.",
    ),
    PermissionSpec(
        "crm:tags:manage",
        "crm",
        "tags",
        "manage",
        "Create, delete, and apply CRM tags.",
    ),
)

CRM_2B_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "crm:pipelines:manage",
        "crm",
        "pipelines",
        "manage",
        "Create, update, reorder, archive, and delete CRM pipelines and stages.",
    ),
    PermissionSpec("crm:deals:read", "crm", "deals", "read", "View owned CRM deals."),
    PermissionSpec(
        "crm:deals:read_all", "crm", "deals", "read_all", "View all tenant CRM deals."
    ),
    PermissionSpec("crm:deals:create", "crm", "deals", "create", "Create CRM deals."),
    PermissionSpec("crm:deals:update", "crm", "deals", "update", "Update CRM deal fields."),
    PermissionSpec("crm:deals:delete", "crm", "deals", "delete", "Soft-delete CRM deals."),
    PermissionSpec(
        "crm:deals:assign", "crm", "deals", "assign", "Reassign CRM deal ownership."
    ),
    PermissionSpec(
        "crm:deals:move_stage",
        "crm",
        "deals",
        "move_stage",
        "Move open CRM deals across open pipeline stages.",
    ),
    PermissionSpec(
        "crm:deals:close",
        "crm",
        "deals",
        "close",
        "Close open CRM deals as won or lost with a win/loss reason.",
    ),
    PermissionSpec(
        "crm:deals:reopen",
        "crm",
        "deals",
        "reopen",
        "Reopen closed CRM deals back into an open pipeline stage.",
    ),
    PermissionSpec(
        "crm:deals:export",
        "crm",
        "deals",
        "export",
        "Export visible CRM deals to CSV.",
    ),
)

ALL_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PHASE1_PERMISSIONS + CRM_2A_PERMISSIONS + CRM_2B_PERMISSIONS
)

ORG_ADMIN_PERMISSION_CODES: tuple[str, ...] = tuple(p.code for p in ALL_PERMISSIONS)

ORG_MEMBER_PERMISSION_CODES: tuple[str, ...] = (
    "organizations:organization:read",
    "organizations:settings:read",
    "organizations:branches:read",
    "users:membership:read",
    "rbac:role:read",
)

SALES_MANAGER_PERMISSION_CODES: tuple[str, ...] = ORG_MEMBER_PERMISSION_CODES + (
    "crm:leads:read",
    "crm:leads:read_all",
    "crm:leads:create",
    "crm:leads:update",
    "crm:leads:delete",
    "crm:leads:claim",
    "crm:leads:assign",
    "crm:leads:convert",
    "crm:leads:export",
    "crm:accounts:read",
    "crm:accounts:read_all",
    "crm:accounts:create",
    "crm:accounts:update",
    "crm:accounts:delete",
    "crm:accounts:assign",
    "crm:contacts:read",
    "crm:contacts:read_all",
    "crm:contacts:create",
    "crm:contacts:update",
    "crm:contacts:delete",
    "crm:lead_sources:manage",
    "crm:tags:manage",
    "crm:pipelines:manage",
    "crm:deals:read",
    "crm:deals:read_all",
    "crm:deals:create",
    "crm:deals:update",
    "crm:deals:delete",
    "crm:deals:assign",
    "crm:deals:move_stage",
    "crm:deals:close",
    "crm:deals:reopen",
    "crm:deals:export",
)

SALES_REP_PERMISSION_CODES: tuple[str, ...] = ORG_MEMBER_PERMISSION_CODES + (
    "crm:leads:read",
    "crm:leads:create",
    "crm:leads:update",
    "crm:leads:claim",
    "crm:leads:convert",
    "crm:accounts:read",
    "crm:accounts:create",
    "crm:accounts:update",
    "crm:contacts:read",
    "crm:contacts:create",
    "crm:contacts:update",
    "crm:deals:read",
    "crm:deals:create",
    "crm:deals:update",
    "crm:deals:move_stage",
    "crm:deals:close",
)

READ_ONLY_PERMISSION_CODES: tuple[str, ...] = ORG_MEMBER_PERMISSION_CODES + (
    "crm:leads:read",
    "crm:leads:read_all",
    "crm:accounts:read",
    "crm:accounts:read_all",
    "crm:contacts:read",
    "crm:contacts:read_all",
    "crm:deals:read",
    "crm:deals:read_all",
)
