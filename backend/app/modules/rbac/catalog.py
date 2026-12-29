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

CRM_2C_PERMISSIONS: tuple[PermissionSpec, ...] = (
    # Activities
    PermissionSpec(
        "crm:activities:read",
        "crm",
        "activities",
        "read",
        "View CRM activity logs on visible records.",
    ),
    PermissionSpec(
        "crm:activities:create",
        "crm",
        "activities",
        "create",
        "Log new CRM activities on visible records.",
    ),
    PermissionSpec(
        "crm:activities:update",
        "crm",
        "activities",
        "update",
        "Update CRM activity logs on visible records.",
    ),
    PermissionSpec(
        "crm:activities:delete",
        "crm",
        "activities",
        "delete",
        "Soft-delete CRM activity logs on visible records.",
    ),
    # Tasks
    PermissionSpec("crm:tasks:read", "crm", "tasks", "read", "View accessible CRM tasks."),
    PermissionSpec(
        "crm:tasks:read_all",
        "crm",
        "tasks",
        "read_all",
        "View all tenant CRM tasks on visible parent records.",
    ),
    PermissionSpec("crm:tasks:create", "crm", "tasks", "create", "Create CRM tasks."),
    PermissionSpec(
        "crm:tasks:update",
        "crm",
        "tasks",
        "update",
        "Update, complete, and reopen accessible CRM tasks.",
    ),
    PermissionSpec(
        "crm:tasks:delete",
        "crm",
        "tasks",
        "delete",
        "Soft-delete accessible CRM tasks.",
    ),
    PermissionSpec(
        "crm:tasks:assign",
        "crm",
        "tasks",
        "assign",
        "Assign or reassign CRM tasks to active tenant members.",
    ),
    # Notes
    PermissionSpec(
        "crm:notes:read",
        "crm",
        "notes",
        "read",
        "View CRM notes on visible records.",
    ),
    PermissionSpec(
        "crm:notes:create",
        "crm",
        "notes",
        "create",
        "Add CRM notes on visible records.",
    ),
    PermissionSpec(
        "crm:notes:update",
        "crm",
        "notes",
        "update",
        "Edit CRM notes on visible records.",
    ),
    PermissionSpec(
        "crm:notes:delete",
        "crm",
        "notes",
        "delete",
        "Soft-delete CRM notes on visible records.",
    ),
)

CRM_REPORT_READ = "crm:reports:read"
CRM_REPORT_EXPORT = "crm:reports:export"
CRM_2D_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(CRM_REPORT_READ, "crm", "reports", "read", "View scoped CRM reports."),
    PermissionSpec(CRM_REPORT_EXPORT, "crm", "reports", "export", "Export scoped CRM reports."),
)
CRM_2D_PERMISSION_CODES = frozenset(spec.code for spec in CRM_2D_PERMISSIONS)

SALES_2E_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "sales:products:read",
        "sales",
        "products",
        "read",
        "View product/service catalog items.",
    ),
    PermissionSpec(
        "sales:products:manage",
        "sales",
        "products",
        "manage",
        "Create, update, deactivate, and soft-delete catalog products.",
    ),
    PermissionSpec(
        "sales:price_books:read",
        "sales",
        "price_books",
        "read",
        "View default and accessible customer price books and entries.",
    ),
    PermissionSpec(
        "sales:price_books:manage",
        "sales",
        "price_books",
        "manage",
        "Create, update, and soft-delete price books and pricing entries.",
    ),
    PermissionSpec(
        "sales:quotations:read",
        "sales",
        "quotations",
        "read",
        "View own (and parent-visible) quotations and quote versions.",
    ),
    PermissionSpec(
        "sales:quotations:read_all",
        "sales",
        "quotations",
        "read_all",
        "View all tenant quotations on visible CRM parent records.",
    ),
    PermissionSpec(
        "sales:quotations:create",
        "sales",
        "quotations",
        "create",
        "Create draft quotations and new quote versions.",
    ),
    PermissionSpec(
        "sales:quotations:update",
        "sales",
        "quotations",
        "update",
        "Edit draft quotations/lines and submit revisions.",
    ),
    PermissionSpec(
        "sales:quotations:send",
        "sales",
        "quotations",
        "send",
        "Mark draft quotation/version as sent to customer.",
    ),
    PermissionSpec(
        "sales:quotations:accept",
        "sales",
        "quotations",
        "accept",
        "Mark sent quotation as accepted (locks commercial snapshot).",
    ),
    PermissionSpec(
        "sales:quotations:reject",
        "sales",
        "quotations",
        "reject",
        "Mark sent quotation as rejected with reason or cancel.",
    ),
    PermissionSpec(
        "sales:quotations:assign",
        "sales",
        "quotations",
        "assign",
        "Reassign quotation ownership across active members.",
    ),
    PermissionSpec(
        "sales:quotations:override_price",
        "sales",
        "quotations",
        "override_price",
        "Override resolved unit price or price-book max discount on deal, quote, and order lines.",
    ),
    PermissionSpec(
        "sales:quotations:delete",
        "sales",
        "quotations",
        "delete",
        "Soft-delete draft or cancelled quotations.",
    ),
    PermissionSpec(
        "sales:orders:read",
        "sales",
        "orders",
        "read",
        "View own (and parent-visible) sales orders.",
    ),
    PermissionSpec(
        "sales:orders:read_all",
        "sales",
        "orders",
        "read_all",
        "View all tenant sales orders on visible CRM parent records.",
    ),
    PermissionSpec(
        "sales:orders:create",
        "sales",
        "orders",
        "create",
        "Create draft sales orders or convert accepted quotations.",
    ),
    PermissionSpec(
        "sales:orders:update",
        "sales",
        "orders",
        "update",
        "Edit draft order notes and lines prior to confirmation.",
    ),
    PermissionSpec(
        "sales:orders:confirm",
        "sales",
        "orders",
        "confirm",
        "Confirm a draft sales order (locks order and readies Phase 3 handoffs).",
    ),
    PermissionSpec(
        "sales:orders:cancel",
        "sales",
        "orders",
        "cancel",
        "Cancel a draft or un-handed-off sales order.",
    ),
    PermissionSpec(
        "sales:orders:assign",
        "sales",
        "orders",
        "assign",
        "Reassign sales order ownership across active members.",
    ),
    PermissionSpec(
        "sales:orders:handoff_invoice",
        "sales",
        "orders",
        "handoff_invoice",
        "Trigger invoicing handoff on a confirmed sales order.",
    ),
    PermissionSpec(
        "sales:orders:delete",
        "sales",
        "orders",
        "delete",
        "Soft-delete unconfirmed draft or cancelled sales orders.",
    ),
)
SALES_2E_PERMISSION_CODES = frozenset(spec.code for spec in SALES_2E_PERMISSIONS)

INVENTORY_3A_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "inventory:warehouses:read",
        "inventory",
        "warehouses",
        "read",
        "View inventory warehouses.",
    ),
    PermissionSpec(
        "inventory:warehouses:manage",
        "inventory",
        "warehouses",
        "manage",
        "Create, update, and soft-delete inventory warehouses.",
    ),
    PermissionSpec(
        "inventory:stock:read",
        "inventory",
        "stock",
        "read",
        "View stock balances, low-stock alerts, and immutable stock ledger entries.",
    ),
    PermissionSpec(
        "inventory:stock:adjust",
        "inventory",
        "stock",
        "adjust",
        "Post stock adjustments, opening balances, and reorder points.",
    ),
    PermissionSpec(
        "inventory:stock:export",
        "inventory",
        "stock",
        "export",
        "Export stock balances and stock ledger entries as CSV.",
    ),
    PermissionSpec(
        "inventory:transfers:read",
        "inventory",
        "transfers",
        "read",
        "View inter-warehouse stock transfers.",
    ),
    PermissionSpec(
        "inventory:transfers:create",
        "inventory",
        "transfers",
        "create",
        "Create and edit draft inter-warehouse stock transfers.",
    ),
    PermissionSpec(
        "inventory:transfers:dispatch",
        "inventory",
        "transfers",
        "dispatch",
        "Dispatch draft stock transfers into transit.",
    ),
    PermissionSpec(
        "inventory:transfers:receive",
        "inventory",
        "transfers",
        "receive",
        "Receive in-transit stock transfers into destination warehouses.",
    ),
    PermissionSpec(
        "inventory:transfers:cancel",
        "inventory",
        "transfers",
        "cancel",
        "Cancel draft or in-transit stock transfers.",
    ),
    PermissionSpec(
        "inventory:reservations:read",
        "inventory",
        "reservations",
        "read",
        "View sales order stock reservations.",
    ),
    PermissionSpec(
        "inventory:reservations:manage",
        "inventory",
        "reservations",
        "manage",
        "Manually release active sales order stock reservations.",
    ),
)
INVENTORY_3A_PERMISSION_CODES = frozenset(spec.code for spec in INVENTORY_3A_PERMISSIONS)

PROCUREMENT_3B_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "procurement:suppliers:read",
        "procurement",
        "suppliers",
        "read",
        "View tenant-wide supplier directory.",
    ),
    PermissionSpec(
        "procurement:suppliers:manage",
        "procurement",
        "suppliers",
        "manage",
        "Create, update, and soft-delete suppliers.",
    ),
    PermissionSpec(
        "procurement:suppliers:export",
        "procurement",
        "suppliers",
        "export",
        "Export suppliers as CSV.",
    ),
    PermissionSpec(
        "procurement:requisitions:read",
        "procurement",
        "requisitions",
        "read",
        "View own purchase requisitions.",
    ),
    PermissionSpec(
        "procurement:requisitions:read_all",
        "procurement",
        "requisitions",
        "read_all",
        "View all tenant purchase requisitions.",
    ),
    PermissionSpec(
        "procurement:requisitions:create",
        "procurement",
        "requisitions",
        "create",
        "Create draft purchase requisitions.",
    ),
    PermissionSpec(
        "procurement:requisitions:update",
        "procurement",
        "requisitions",
        "update",
        "Edit or delete draft/rejected purchase requisitions.",
    ),
    PermissionSpec(
        "procurement:requisitions:submit",
        "procurement",
        "requisitions",
        "submit",
        "Submit draft purchase requisitions for approval.",
    ),
    PermissionSpec(
        "procurement:requisitions:approve",
        "procurement",
        "requisitions",
        "approve",
        "Approve submitted purchase requisitions (SoD enforced).",
    ),
    PermissionSpec(
        "procurement:requisitions:reject",
        "procurement",
        "requisitions",
        "reject",
        "Reject submitted purchase requisitions with a reason.",
    ),
    PermissionSpec(
        "procurement:requisitions:convert",
        "procurement",
        "requisitions",
        "convert",
        "Convert approved purchase requisitions to draft purchase orders.",
    ),
    PermissionSpec(
        "procurement:orders:read",
        "procurement",
        "orders",
        "read",
        "View own purchase orders.",
    ),
    PermissionSpec(
        "procurement:orders:read_all",
        "procurement",
        "orders",
        "read_all",
        "View all tenant purchase orders.",
    ),
    PermissionSpec(
        "procurement:orders:create",
        "procurement",
        "orders",
        "create",
        "Create draft purchase orders.",
    ),
    PermissionSpec(
        "procurement:orders:update",
        "procurement",
        "orders",
        "update",
        "Edit or delete draft/cancelled purchase orders.",
    ),
    PermissionSpec(
        "procurement:orders:approve",
        "procurement",
        "orders",
        "approve",
        "Approve draft purchase orders (SoD enforced).",
    ),
    PermissionSpec(
        "procurement:orders:send",
        "procurement",
        "orders",
        "send",
        "Mark approved purchase orders as sent to supplier.",
    ),
    PermissionSpec(
        "procurement:orders:cancel",
        "procurement",
        "orders",
        "cancel",
        "Cancel unreceived purchase orders.",
    ),
    PermissionSpec(
        "procurement:orders:close",
        "procurement",
        "orders",
        "close",
        "Close partially received or service-only purchase orders.",
    ),
    PermissionSpec(
        "procurement:orders:export",
        "procurement",
        "orders",
        "export",
        "Export purchase orders as CSV.",
    ),
    PermissionSpec(
        "procurement:receipts:read",
        "procurement",
        "receipts",
        "read",
        "View goods receipt notes and return-to-supplier reversals.",
    ),
    PermissionSpec(
        "procurement:receipts:create",
        "procurement",
        "receipts",
        "create",
        "Create, edit, and delete draft goods receipt notes.",
    ),
    PermissionSpec(
        "procurement:receipts:post",
        "procurement",
        "receipts",
        "post",
        "Post draft goods receipt notes into 3A inventory.",
    ),
    PermissionSpec(
        "procurement:receipts:reverse",
        "procurement",
        "receipts",
        "reverse",
        "Reverse posted goods receipt notes via Return-to-Supplier.",
    ),
    PermissionSpec(
        "procurement:receipts:export",
        "procurement",
        "receipts",
        "export",
        "Export goods receipt notes as CSV.",
    ),
)
PROCUREMENT_3B_PERMISSION_CODES = frozenset(spec.code for spec in PROCUREMENT_3B_PERMISSIONS)

FINANCE_3C_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "finance:accounts:read",
        "finance",
        "accounts",
        "read",
        "View the organization chart of accounts.",
    ),
    PermissionSpec(
        "finance:accounts:manage",
        "finance",
        "accounts",
        "manage",
        "Initialize, create, update, deactivate, and delete unused GL accounts.",
    ),
    PermissionSpec(
        "finance:periods:read",
        "finance",
        "periods",
        "read",
        "View fiscal years and monthly accounting periods.",
    ),
    PermissionSpec(
        "finance:periods:manage",
        "finance",
        "periods",
        "manage",
        "Create fiscal years and initialize monthly accounting periods.",
    ),
    PermissionSpec(
        "finance:periods:close",
        "finance",
        "periods",
        "close",
        "Soft-close or hard-close accounting periods and fiscal years.",
    ),
    PermissionSpec(
        "finance:periods:reopen",
        "finance",
        "periods",
        "reopen",
        "Reopen soft-closed or hard-closed accounting periods with audit reason.",
    ),
    PermissionSpec(
        "finance:periods:post_closed",
        "finance",
        "periods",
        "post_closed",
        "Post adjusting journal entries into soft-closed periods with override reason.",
    ),
    PermissionSpec(
        "finance:journals:read",
        "finance",
        "journals",
        "read",
        "View general ledger journal entries and lines.",
    ),
    PermissionSpec(
        "finance:journals:create",
        "finance",
        "journals",
        "create",
        "Create draft manual and opening-balance journal entries.",
    ),
    PermissionSpec(
        "finance:journals:update",
        "finance",
        "journals",
        "update",
        "Edit or soft-delete draft journal entries.",
    ),
    PermissionSpec(
        "finance:journals:post",
        "finance",
        "journals",
        "post",
        "Post balanced draft journal entries to the general ledger (SoD enforced).",
    ),
    PermissionSpec(
        "finance:journals:reverse",
        "finance",
        "journals",
        "reverse",
        "Reverse posted journal entries with reciprocal reversal journals.",
    ),
    PermissionSpec(
        "finance:journals:export",
        "finance",
        "journals",
        "export",
        "Export general ledger journal entries as CSV.",
    ),
    PermissionSpec(
        "finance:reports:read",
        "finance",
        "reports",
        "read",
        "View trial balance, general ledger, profit & loss, and balance sheet reports.",
    ),
    PermissionSpec(
        "finance:reports:export",
        "finance",
        "reports",
        "export",
        "Export financial reports as CSV.",
    ),
    PermissionSpec(
        "finance:settings:read",
        "finance",
        "settings",
        "read",
        "View organization finance and general ledger configuration.",
    ),
)
FINANCE_3C_PERMISSION_CODES = frozenset(spec.code for spec in FINANCE_3C_PERMISSIONS)

AR_3D1_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "finance:taxes:read",
        "finance",
        "taxes",
        "read",
        "View tax and GST rate definitions.",
    ),
    PermissionSpec(
        "finance:taxes:manage",
        "finance",
        "taxes",
        "manage",
        "Create, update, deactivate, and delete unused tax rates.",
    ),
    PermissionSpec(
        "finance:invoices:read",
        "finance",
        "invoices",
        "read",
        "View AR customer invoices and line details.",
    ),
    PermissionSpec(
        "finance:invoices:create",
        "finance",
        "invoices",
        "create",
        "Create draft AR invoices manually or from sales orders.",
    ),
    PermissionSpec(
        "finance:invoices:update",
        "finance",
        "invoices",
        "update",
        "Edit or delete draft AR invoices and override place of supply.",
    ),
    PermissionSpec(
        "finance:invoices:issue",
        "finance",
        "invoices",
        "issue",
        "Issue balanced AR invoices to GL and allocate Rule 46(b) serial numbers.",
    ),
    PermissionSpec(
        "finance:invoices:void",
        "finance",
        "invoices",
        "void",
        "Void issued AR invoices within the original fiscal period.",
    ),
    PermissionSpec(
        "finance:invoices:export",
        "finance",
        "invoices",
        "export",
        "Export AR invoices as CSV.",
    ),
    PermissionSpec(
        "finance:notes:read",
        "finance",
        "notes",
        "read",
        "View AR credit and debit notes.",
    ),
    PermissionSpec(
        "finance:notes:create",
        "finance",
        "notes",
        "create",
        "Create draft AR credit and debit notes linked to issued invoices.",
    ),
    PermissionSpec(
        "finance:notes:update",
        "finance",
        "notes",
        "update",
        "Edit or delete draft AR credit and debit notes.",
    ),
    PermissionSpec(
        "finance:notes:issue",
        "finance",
        "notes",
        "issue",
        "Issue AR credit and debit notes to GL and allocate serial numbers.",
    ),
    PermissionSpec(
        "finance:notes:void",
        "finance",
        "notes",
        "void",
        "Void issued AR credit and debit notes within the original fiscal period.",
    ),
    PermissionSpec(
        "finance:reconciliation:read",
        "finance",
        "reconciliation",
        "read",
        "View AR subledger-to-GL control account reconciliation.",
    ),
)
AR_3D1_PERMISSION_CODES = frozenset(spec.code for spec in AR_3D1_PERMISSIONS)

# Phase 3D-2a Inventory-to-GL & cutover permissions (Organization Admin default only).
INVENTORY_GL_3D2A_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "finance:inventory_gl:read",
        "finance",
        "inventory_gl",
        "read",
        "View inventory-to-GL cutover preview and control reconciliation.",
    ),
    PermissionSpec(
        "finance:inventory_gl:manage",
        "finance",
        "inventory_gl",
        "manage",
        "Activate inventory-to-GL cutover and post opening balance delta.",
    ),
)
INVENTORY_GL_3D2A_PERMISSION_CODES = frozenset(
    spec.code for spec in INVENTORY_GL_3D2A_PERMISSIONS
)

# Phase 3D-2b Accounts Payable, Supplier Bills, 3-Way Match & Notes (Organization Admin only).
AP_3D2B_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "finance:ap_bills:read",
        "finance",
        "ap_bills",
        "read",
        "View supplier bills, matching details, and supplier outstanding balances.",
    ),
    PermissionSpec(
        "finance:ap_bills:create",
        "finance",
        "ap_bills",
        "create",
        "Create draft supplier bills (standalone, PO-linked, or from goods receipts).",
    ),
    PermissionSpec(
        "finance:ap_bills:update",
        "finance",
        "ap_bills",
        "update",
        "Edit or delete draft supplier bills.",
    ),
    PermissionSpec(
        "finance:ap_bills:post",
        "finance",
        "ap_bills",
        "post",
        "Post supplier bills to the general ledger and allocate bill numbers.",
    ),
    PermissionSpec(
        "finance:ap_bills:void",
        "finance",
        "ap_bills",
        "void",
        "Void posted supplier bills within the original fiscal period.",
    ),
    PermissionSpec(
        "finance:ap_bills:override_match",
        "finance",
        "ap_bills",
        "override_match",
        "Approve three-way match price-variance overrides with audited justification.",
    ),
    PermissionSpec(
        "finance:ap_bills:export",
        "finance",
        "ap_bills",
        "export",
        "Export supplier bills as formula-safe CSV.",
    ),
    PermissionSpec(
        "finance:ap_notes:read",
        "finance",
        "ap_notes",
        "read",
        "View supplier AP debit and credit notes.",
    ),
    PermissionSpec(
        "finance:ap_notes:create",
        "finance",
        "ap_notes",
        "create",
        "Create draft supplier AP debit and credit notes.",
    ),
    PermissionSpec(
        "finance:ap_notes:update",
        "finance",
        "ap_notes",
        "update",
        "Edit or delete draft supplier AP debit and credit notes.",
    ),
    PermissionSpec(
        "finance:ap_notes:post",
        "finance",
        "ap_notes",
        "post",
        "Post supplier AP debit and credit notes to the general ledger.",
    ),
    PermissionSpec(
        "finance:ap_notes:void",
        "finance",
        "ap_notes",
        "void",
        "Void posted supplier AP debit and credit notes within the original fiscal period.",
    ),
    PermissionSpec(
        "finance:ap_notes:export",
        "finance",
        "ap_notes",
        "export",
        "Export supplier AP debit and credit notes as formula-safe CSV.",
    ),
    PermissionSpec(
        "finance:ap_reconciliation:read",
        "finance",
        "ap_reconciliation",
        "read",
        "View historical AP control (2100) and GRNI (2150) reconciliations.",
    ),
)
AP_3D2B_PERMISSION_CODES = frozenset(spec.code for spec in AP_3D2B_PERMISSIONS)

# Phase 3D-3a Customer Receipts, Advances & AR Allocations (Organization Admin only).
# Supplier payment writes remain disabled until Phase 3D-3b.
RECEIPTS_3D3A_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "finance:receipts:read",
        "finance",
        "receipts",
        "read",
        "View customer receipts, allocations, advances, and payment accounts.",
    ),
    PermissionSpec(
        "finance:receipts:create",
        "finance",
        "receipts",
        "create",
        "Create draft customer receipts.",
    ),
    PermissionSpec(
        "finance:receipts:update",
        "finance",
        "receipts",
        "update",
        "Edit draft customer receipts and cancel unposted receipts.",
    ),
    PermissionSpec(
        "finance:receipts:submit",
        "finance",
        "receipts",
        "submit",
        "Submit draft customer receipts for independent posting review.",
    ),
    PermissionSpec(
        "finance:receipts:post",
        "finance",
        "receipts",
        "post",
        "Approve/reject and post customer receipts with optional initial allocations.",
    ),
    PermissionSpec(
        "finance:receipts:allocate",
        "finance",
        "receipts",
        "allocate",
        "Allocate unapplied customer advances to issued AR invoices.",
    ),
    PermissionSpec(
        "finance:receipts:unapply",
        "finance",
        "receipts",
        "unapply",
        "Fully unapply individual receipt allocations back to customer advance.",
    ),
    PermissionSpec(
        "finance:receipts:reverse",
        "finance",
        "receipts",
        "reverse",
        "Reverse posted customer receipts (unwinding all active allocations).",
    ),
    PermissionSpec(
        "finance:receipts:manage_settings",
        "finance",
        "receipts",
        "manage_settings",
        "Configure payment bank/cash accounts and activate customer receipts.",
    ),
    PermissionSpec(
        "finance:receipts:export",
        "finance",
        "receipts",
        "export",
        "Export customer receipts to CSV.",
    ),
)
RECEIPTS_3D3A_PERMISSION_CODES = frozenset(spec.code for spec in RECEIPTS_3D3A_PERMISSIONS)

# Phase 3D-3b Supplier Payments, Advances & AP Allocations (Organization Admin only).
SUPPLIER_PAYMENTS_3D3B_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "finance:supplier_payments:read",
        "finance",
        "supplier_payments",
        "read",
        "View supplier payments, allocations, advances, and payment accounts.",
    ),
    PermissionSpec(
        "finance:supplier_payments:create",
        "finance",
        "supplier_payments",
        "create",
        "Create draft supplier payments.",
    ),
    PermissionSpec(
        "finance:supplier_payments:update",
        "finance",
        "supplier_payments",
        "update",
        "Edit draft supplier payments and cancel unposted supplier payments.",
    ),
    PermissionSpec(
        "finance:supplier_payments:submit",
        "finance",
        "supplier_payments",
        "submit",
        "Submit draft supplier payments for independent posting review.",
    ),
    PermissionSpec(
        "finance:supplier_payments:post",
        "finance",
        "supplier_payments",
        "post",
        "Approve/reject and post supplier payments with optional initial allocations.",
    ),
    PermissionSpec(
        "finance:supplier_payments:allocate",
        "finance",
        "supplier_payments",
        "allocate",
        "Allocate unapplied supplier advances to posted AP supplier bills.",
    ),
    PermissionSpec(
        "finance:supplier_payments:unapply",
        "finance",
        "supplier_payments",
        "unapply",
        "Fully unapply individual supplier payment allocations back to supplier advance.",
    ),
    PermissionSpec(
        "finance:supplier_payments:reverse",
        "finance",
        "supplier_payments",
        "reverse",
        "Reverse posted supplier payments (unwinding all active allocations).",
    ),
    PermissionSpec(
        "finance:supplier_payments:manage_settings",
        "finance",
        "supplier_payments",
        "manage_settings",
        "Configure payment bank/cash accounts and activate supplier payments.",
    ),
    PermissionSpec(
        "finance:supplier_payments:export",
        "finance",
        "supplier_payments",
        "export",
        "Export supplier payments to CSV.",
    ),
)
SUPPLIER_PAYMENTS_3D3B_PERMISSION_CODES = frozenset(
    spec.code for spec in SUPPLIER_PAYMENTS_3D3B_PERMISSIONS
)

# Phase 3D-3c Historical AR/AP Aging report permissions (Organization Admin only).
AGING_3D3C_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "finance:ar_aging:read",
        "finance",
        "ar_aging",
        "read",
        "View historical AR aging summary, details, and control bridge.",
    ),
    PermissionSpec(
        "finance:ar_aging:export",
        "finance",
        "ar_aging",
        "export",
        "Export historical AR aging details as formula-safe CSV.",
    ),
    PermissionSpec(
        "finance:ap_aging:read",
        "finance",
        "ap_aging",
        "read",
        "View historical AP aging summary, details, and control bridge.",
    ),
    PermissionSpec(
        "finance:ap_aging:export",
        "finance",
        "ap_aging",
        "export",
        "Export historical AP aging details as formula-safe CSV.",
    ),
)
AGING_3D3C_PERMISSION_CODES = frozenset(spec.code for spec in AGING_3D3C_PERMISSIONS)

PRE_REPORT_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PHASE1_PERMISSIONS + CRM_2A_PERMISSIONS + CRM_2B_PERMISSIONS + CRM_2C_PERMISSIONS
)
ALL_PERMISSIONS = (
    PRE_REPORT_PERMISSIONS
    + CRM_2D_PERMISSIONS
    + SALES_2E_PERMISSIONS
    + INVENTORY_3A_PERMISSIONS
    + PROCUREMENT_3B_PERMISSIONS
    + FINANCE_3C_PERMISSIONS
    + AR_3D1_PERMISSIONS
    + INVENTORY_GL_3D2A_PERMISSIONS
    + AP_3D2B_PERMISSIONS
    + RECEIPTS_3D3A_PERMISSIONS
    + SUPPLIER_PAYMENTS_3D3B_PERMISSIONS
    + AGING_3D3C_PERMISSIONS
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
    CRM_REPORT_READ,
    CRM_REPORT_EXPORT,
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
    "crm:activities:read",
    "crm:activities:create",
    "crm:activities:update",
    "crm:activities:delete",
    "crm:tasks:read",
    "crm:tasks:read_all",
    "crm:tasks:create",
    "crm:tasks:update",
    "crm:tasks:delete",
    "crm:tasks:assign",
    "crm:notes:read",
    "crm:notes:create",
    "crm:notes:update",
    "crm:notes:delete",
    *tuple(spec.code for spec in SALES_2E_PERMISSIONS),
    *tuple(spec.code for spec in INVENTORY_3A_PERMISSIONS),
    *tuple(spec.code for spec in PROCUREMENT_3B_PERMISSIONS),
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
    "crm:activities:read",
    "crm:activities:create",
    "crm:activities:update",
    "crm:tasks:read",
    "crm:tasks:create",
    "crm:tasks:update",
    "crm:notes:read",
    "crm:notes:create",
    "crm:notes:update",
    "sales:products:read",
    "sales:price_books:read",
    "sales:quotations:read",
    "sales:quotations:create",
    "sales:quotations:update",
    "sales:quotations:send",
    "sales:orders:read",
    "sales:orders:create",
    "sales:orders:update",
    "inventory:warehouses:read",
    "inventory:stock:read",
    "inventory:reservations:read",
    "procurement:requisitions:read",
    "procurement:requisitions:create",
    "procurement:requisitions:update",
    "procurement:requisitions:submit",
)

READ_ONLY_PERMISSION_CODES: tuple[str, ...] = ORG_MEMBER_PERMISSION_CODES + (
    CRM_REPORT_READ,
    "crm:leads:read",
    "crm:leads:read_all",
    "crm:accounts:read",
    "crm:accounts:read_all",
    "crm:contacts:read",
    "crm:contacts:read_all",
    "crm:deals:read",
    "crm:deals:read_all",
    "crm:activities:read",
    "crm:tasks:read",
    "crm:tasks:read_all",
    "crm:notes:read",
    "sales:products:read",
    "sales:price_books:read",
    "sales:quotations:read",
    "sales:quotations:read_all",
    "sales:orders:read",
    "sales:orders:read_all",
    "inventory:warehouses:read",
    "inventory:stock:read",
    "inventory:transfers:read",
    "inventory:reservations:read",
    "procurement:suppliers:read",
    "procurement:requisitions:read",
    "procurement:requisitions:read_all",
    "procurement:orders:read",
    "procurement:orders:read_all",
    "procurement:receipts:read",
)
