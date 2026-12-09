# Phase 1 Entity-Relationship Diagram & Schema Overview

This document captures the relational schema implemented across Phase 1 Alembic revisions (`20261210_0002` through `20261210_0006`).

## Mermaid ER Diagram

```mermaid
erDiagram
    organizations ||--|| organization_settings : has
    organizations ||--o{ branches : contains
    organizations ||--o{ organization_memberships : scopes
    organizations ||--o{ organization_invitations : issues
    organizations ||--o{ roles : defines
    organizations ||--o{ audit_logs : records

    users ||--|| user_profiles : owns
    users ||--o{ organization_memberships : holds
    users ||--o{ auth_sessions : opens

    organization_memberships ||--o{ membership_role_assignments : granted
    roles ||--o{ membership_role_assignments : assigned_via
    roles ||--o{ role_permissions : includes
    permissions ||--o{ role_permissions : mapped_to

    organizations {
        uuid id PK
        string name
        string slug UK
        string status
        string industry
        timestamptz deleted_at
    }
    organization_settings {
        uuid id PK
        uuid tenant_id FK
        string default_currency
        string default_timezone
        jsonb feature_flags
        jsonb security_settings
    }
    branches {
        uuid id PK
        uuid tenant_id FK
        string code
        string name
        boolean is_headquarters
        string status
        jsonb address
    }
    users {
        uuid id PK
        string email UK
        string password_hash
        string status
        boolean is_email_verified
    }
    user_profiles {
        uuid id PK
        uuid user_id FK
        string full_name
        string job_title
        string timezone
        string locale
        jsonb preferences
    }
    organization_memberships {
        uuid id PK
        uuid tenant_id FK
        uuid user_id FK
        string status
        boolean is_default
        timestamptz joined_at
    }
    organization_invitations {
        uuid id PK
        uuid tenant_id FK
        string email
        string token_hash UK
        string status
        uuid role_id
        timestamptz expires_at
    }
    auth_sessions {
        uuid id PK
        uuid user_id FK
        uuid active_organization_id
        uuid token_family_id
        string current_refresh_jti UK
        timestamptz expires_at
        timestamptz revoked_at
    }
    permissions {
        uuid id PK
        string code UK
        string module
        string resource
        string action
    }
    roles {
        uuid id PK
        uuid tenant_id FK
        string name
        string slug
        boolean is_system
    }
    role_permissions {
        uuid id PK
        uuid tenant_id FK
        uuid role_id FK
        uuid permission_id FK
    }
    membership_role_assignments {
        uuid id PK
        uuid tenant_id FK
        uuid membership_id FK
        uuid role_id FK
    }
    audit_logs {
        uuid id PK
        uuid tenant_id FK
        uuid actor_user_id
        uuid actor_membership_id
        string action
        string resource_type
        string resource_id
        string request_id
        jsonb metadata
        timestamptz created_at
    }
```

## Table Isolation & Privilege Matrix

| Table | Alembic Revision | Scope | PostgreSQL RLS (`FORCE`) | Runtime `app_runtime` Grants |
| :--- | :--- | :--- | :--- | :--- |
| `organizations` | `20261210_0002` | Tenant root | Yes (`FORCE`) | `SELECT, INSERT, UPDATE, DELETE` scoped via `current_app_tenant_id()` / `current_app_user_id()` |
| `organization_settings` | `20261210_0002` | Tenant-owned | Yes (`FORCE`) | Tenant-scoped DML |
| `branches` | `20261210_0002` | Tenant-owned | Yes (`FORCE`) | Tenant-scoped DML |
| `users` | `20261210_0003` | Global identity | No | DML via authenticated flows |
| `user_profiles` | `20261210_0003` | Global user-owned | No | DML via authenticated user flows |
| `organization_memberships` | `20261210_0003` | Tenant + User bridge | Yes (`FORCE`) | `SELECT` permitted for active `tenant_id` or authenticated `current_app_user_id()`; writes strictly tenant-scoped or user-accepted |
| `organization_invitations` | `20261210_0003` | Tenant-owned | Yes (`FORCE`) | Tenant-scoped, plus controlled accept match via `current_app_invitation_token_hash()` |
| `auth_sessions` | `20261210_0004` | Global user sessions | No | Session issuance, refresh rotation, family revocation |
| `permissions` | `20261210_0005` | Global static catalog | No | **Read-only (`SELECT`)** (`INSERT, UPDATE, DELETE, TRUNCATE` revoked) |
| `roles` | `20261210_0005` | Tenant-owned | Yes (`FORCE`) | Tenant-scoped DML |
| `role_permissions` | `20261210_0005` | Tenant-owned | Yes (`FORCE`) | Tenant-scoped DML |
| `membership_role_assignments` | `20261210_0005` | Tenant-owned | Yes (`FORCE`) | Tenant-scoped DML |
| `audit_logs` | `20261210_0006` | Tenant-owned | Yes (`FORCE`) | **Append-only (`SELECT, INSERT`)** (`UPDATE, DELETE, TRUNCATE` revoked + PG trigger `trg_audit_logs_immutable`) |
