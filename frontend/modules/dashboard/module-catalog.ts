export interface SuiteModuleItem {
  name: string;
  domain: string;
  phase: string;
  summary: string;
}

export const SUITE_MODULES: SuiteModuleItem[] = [
  {
    name: "Identity, Tenants & RBAC",
    domain: "Foundation",
    phase: "Phase 1",
    summary: "HttpOnly cookie auth, CSRF, tenant isolation (RLS), and fine-grained permissions.",
  },
  {
    name: "CRM & Sales Pipeline",
    domain: "Customer & Revenue",
    phase: "Phase 2",
    summary: "Leads, accounts, opportunities, quotations, sales orders, and invoicing handoff.",
  },
  {
    name: "Inventory & Procurement",
    domain: "Supply Chain",
    phase: "Phase 3",
    summary: "Multi-warehouse stock ledger, purchase orders, goods receipts, and 3-way matching.",
  },
  {
    name: "Finance & General Ledger",
    domain: "Financials",
    phase: "Phase 3",
    summary: "Chart of accounts, double-entry immutable ledger, AP/AR, and tax rules.",
  },
  {
    name: "HRMS, Projects & Manufacturing",
    domain: "Operations",
    phase: "Phase 4",
    summary: "Employee directory, leave, project timesheets, bills of materials, and work orders.",
  },
  {
    name: "AI Assistant & Automation",
    domain: "Intelligence",
    phase: "Phase 5",
    summary: "Tenant-isolated pgvector RAG, document extraction, and automated workflows.",
  },
];
