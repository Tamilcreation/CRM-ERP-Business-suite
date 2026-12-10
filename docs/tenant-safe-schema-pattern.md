# Tenant-Safe Schema Pattern

Every new tenant-scoped table introduced in Business Suite (Phase 2 CRM/ERP and beyond) **must** follow this schema standard.

## 1. Mandatory `tenant_id` Column & Index

- Include `tenant_id UUID NOT NULL` referencing `organizations(id)` (via `TenantScopedMixin`).
- Index `tenant_id` (and place `tenant_id` first in composite lookup indexes, e.g., `(tenant_id, status)` or `(tenant_id, created_at)`).

## 2. Composite `(tenant_id, id)` Unique Target

- Any tenant-scoped table that can be referenced by child tenant tables **must** declare a composite unique constraint on `(tenant_id, id)`:

```python
UniqueConstraint("tenant_id", "id", name="uq_<table_name>_tenant_id_id")
```

## 3. Composite Foreign Keys (`tenant_id, target_id`)

- Never link a tenant-scoped child table to a tenant-scoped parent using only `target_id`.
- Always enforce tenant-bound composite foreign keys:

```python
ForeignKeyConstraint(
    ["tenant_id", "parent_id"],
    ["parent_table.tenant_id", "parent_table.id"],
    name="fk_<child>_tenant_<parent>",
    ondelete="CASCADE",  # or RESTRICT
)
```

- For optional (nullable) tenant-scoped foreign keys (e.g., `organization_invitations.role_id`), PostgreSQL's default `MATCH SIMPLE` skips the check when the nullable column is `NULL` and enforces `(tenant_id, role_id)` whenever non-null. Prefer `ON DELETE RESTRICT` or column-list `ON DELETE SET NULL (col)` so `tenant_id` is never nulled.

## 4. `ENABLE` + `FORCE ROW LEVEL SECURITY`

- Every tenant-scoped table **must** enable and force RLS in the migration that creates it (executed as `db_migrator`, never `app_runtime`):

```sql
ALTER TABLE <table_name> ENABLE ROW LEVEL SECURITY;
ALTER TABLE <table_name> FORCE ROW LEVEL SECURITY;
CREATE POLICY <table_name>_tenant_isolation ON <table_name>
    USING (tenant_id = current_app_tenant_id())
    WITH CHECK (tenant_id = current_app_tenant_id());
```

- Because `current_app_tenant_id()` returns `NULL` when `app.current_tenant_id` is unset or empty, `tenant_id = NULL` evaluates to `NULL` (false) — failing closed by default.
- Runtime queries must execute as `app_runtime` (`NOSUPERUSER`, `NOBYPASSRLS`) inside a transaction with `set_tenant_context(session, tenant_id)` (`set_config('app.current_tenant_id', ..., true)`).

## 5. Soft-Delete Uniqueness (`WHERE deleted_at IS NULL`)

- Tables using `SoftDeleteMixin` (`deleted_at TIMESTAMPTZ NULL`) **must not** use full-table `UNIQUE` constraints on natural/business keys (such as `slug` or `(tenant_id, code)`).
- Instead, define partial unique indexes filtered to active rows:

```python
Index(
    "uq_<table_name>_<key>",
    "tenant_id",
    "code",
    unique=True,
    postgresql_where=text("deleted_at IS NULL"),
    sqlite_where=text("deleted_at IS NULL"),
)
```

- Always include preflight duplicate checks in migrations and verify `upgrade` and `downgrade` reversibility against PostgreSQL 16.
