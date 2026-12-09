# Module Roadmap

## Release Strategy

Modules are delivered iteratively on top of a stable multi-tenant platform core. Each phase delivers end-to-end value across Backend API, Database schema, Frontend UI, and automated tests.

## Phase 1: Foundation & Platform Core

- **Authentication:** Login, token/session management, MFA readiness, password policies, SSO hooks.
- **Organizations (Multi-Tenancy):** Tenant provisioning, tenant configuration, subscription/feature toggles.
- **Users & RBAC:** User lifecycle, invitations, roles, fine-grained permission matrix, audit logging.
- **Shared Core Infrastructure:** API conventions, pagination/filtering, notification hooks, file storage abstraction (S3/MinIO).

## Phase 2: Revenue & Customer Operations

- **CRM:** Accounts, contacts, leads, deal pipeline, activity logs.
- **Sales:** Quotations, sales orders, customer pricing, invoicing handoff.
- **Analytics (Starter):** Executive overview dashboard for pipeline and revenue metrics.

## Phase 3: Supply Chain & Core Financials

- **Inventory:** Product catalog, multi-warehouse stock ledger, stock transfers, low-stock alerts.
- **Procurement:** Suppliers, purchase requisitions, purchase orders, goods receipt notes (GRN).
- **Finance & Accounting:** Chart of accounts, double-entry general ledger, accounts receivable, accounts payable, tax configuration, financial reports.

## Phase 4: Operations, People & Delivery

- **HRMS:** Employee records, departments, leave management, attendance, payroll foundations.
- **Projects:** Project workspaces, tasks, timesheets, billable utilization.
- **Manufacturing:** Multi-level BOMs, work orders, production scheduling, shop-floor consumption.

## Phase 5: Intelligence, Mobility & Industry Extensions

- **AI Assistant:** Document extraction (invoices/POs), natural-language BI queries, agent-assisted workflows.
- **Advanced Analytics:** Forecasting, cohort/margin analysis, custom report builder.
- **Mobile App (Flutter / Dart):** Approvals, field sales CRM, warehouse scanning, and executive KPIs.
- **Industry Extension Packs:** Vertical templates and specialized workflows for target industries.
