"use client";

import { Plus, Search, Trash2, Edit3, Lock } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";

import {
  ACCOUNT_TYPE_OPTIONS,
  FINANCE_PERMS,
  FinanceFeedback,
} from "@/components/finance/finance-helpers";
import { FinanceRouteGuard } from "@/components/finance/finance-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import {
  useCreateAccount,
  useDeleteAccount,
  useFinanceAccounts,
  useFinanceSettings,
  useUpdateAccount,
} from "@/hooks/use-finance";
import { toast } from "@/stores/toast-store";
import type { AccountRead, AccountType } from "@/types/finance";

function buildIndentedAccounts(accounts: AccountRead[]): Array<{
  account: AccountRead;
  depth: number;
}> {
  const byParent = new Map<string | null, AccountRead[]>();
  const idSet = new Set(accounts.map((a) => a.id));
  for (const acct of accounts) {
    const key =
      acct.parent_account_id && idSet.has(acct.parent_account_id)
        ? acct.parent_account_id
        : null;
    const list = byParent.get(key) ?? [];
    list.push(acct);
    byParent.set(key, list);
  }
  for (const list of byParent.values()) {
    list.sort((a, b) => a.code.localeCompare(b.code));
  }

  const out: Array<{ account: AccountRead; depth: number }> = [];
  const visited = new Set<string>();
  const walk = (parentId: string | null, depth: number) => {
    for (const acct of byParent.get(parentId) ?? []) {
      if (visited.has(acct.id)) continue;
      visited.add(acct.id);
      out.push({ account: acct, depth });
      walk(acct.id, depth + 1);
    }
  };
  walk(null, 0);
  for (const acct of accounts) {
    if (!visited.has(acct.id)) out.push({ account: acct, depth: 0 });
  }
  return out;
}

export default function ChartOfAccountsPage() {
  const { hasPermission } = useAuth();
  const canManage = hasPermission(FINANCE_PERMS.ACCOUNTS_MANAGE);
  const canReadSettings = hasPermission(FINANCE_PERMS.SETTINGS_READ);

  const [typeFilter, setTypeFilter] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState("");
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<AccountRead | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<AccountRead | null>(null);
  const [errorObj, setErrorObj] = useState<unknown>(null);

  const [formCode, setFormCode] = useState("");
  const [formName, setFormName] = useState("");
  const [formType, setFormType] = useState<AccountType>("asset");
  const [formParentId, setFormParentId] = useState("");
  const [formSubtype, setFormSubtype] = useState("");
  const [formIsGroup, setFormIsGroup] = useState(false);
  const [formIsContra, setFormIsContra] = useState(false);
  const [formIsActive, setFormIsActive] = useState(true);
  const [formDescription, setFormDescription] = useState("");

  const settingsQuery = useFinanceSettings(canReadSettings);
  const accountsQuery = useFinanceAccounts({
    account_type: (typeFilter || undefined) as AccountType | undefined,
    q: searchQuery.trim() || undefined,
    limit: 100,
  });
  const allGroupsQuery = useFinanceAccounts({ is_group: true, limit: 100 });

  const createMutation = useCreateAccount();
  const updateMutation = useUpdateAccount();
  const deleteMutation = useDeleteAccount();
  const createIntent = useIdempotencyIntent();

  const hierarchicalRows = useMemo(
    () => buildIndentedAccounts(accountsQuery.data?.items ?? []),
    [accountsQuery.data?.items]
  );

  const compatibleParents = useMemo(() => {
    return (allGroupsQuery.data?.items ?? []).filter(
      (g) => g.account_type === formType && g.id !== editing?.id
    );
  }, [allGroupsQuery.data?.items, formType, editing?.id]);

  function openCreate() {
    createIntent.resetKey();
    setEditing(null);
    setErrorObj(null);
    setFormCode("");
    setFormName("");
    setFormType("asset");
    setFormParentId("");
    setFormSubtype("");
    setFormIsGroup(false);
    setFormIsContra(false);
    setFormIsActive(true);
    setFormDescription("");
    setModalOpen(true);
  }

  function openEdit(acct: AccountRead) {
    setEditing(acct);
    setErrorObj(null);
    setFormCode(acct.code);
    setFormName(acct.name);
    setFormType(acct.account_type);
    setFormParentId(acct.parent_account_id ?? "");
    setFormSubtype(acct.account_subtype ?? "");
    setFormIsGroup(acct.is_group);
    setFormIsContra(acct.is_contra);
    setFormIsActive(acct.is_active);
    setFormDescription(acct.description ?? "");
    setModalOpen(true);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorObj(null);
    try {
      if (editing) {
        await updateMutation.mutateAsync({
          accountId: editing.id,
          payload: {
            expected_version: editing.version,
            name: formName.trim(),
            parent_account_id: formParentId || null,
            account_subtype: formSubtype.trim() || null,
            description: formDescription.trim() || null,
            is_active: formIsActive,
            ...(editing.has_postings || editing.is_system
              ? {}
              : {
                  account_type: formType,
                  is_group: formIsGroup,
                  is_contra: formIsContra,
                }),
          },
        });
        toast({ title: `Account ${editing.code} updated.`, variant: "success" });
      } else {
        const created = await createIntent.runOnce((idempotencyKey) =>
          createMutation.mutateAsync({
            payload: {
              code: formCode.trim(),
              name: formName.trim(),
              account_type: formType,
              parent_account_id: formParentId || null,
              account_subtype: formSubtype.trim() || null,
              is_group: formIsGroup,
              is_contra: formIsContra,
              is_active: formIsActive,
              description: formDescription.trim() || null,
              currency: formIsGroup
                ? null
                : (settingsQuery.data?.gl_functional_currency ?? null),
            },
            idempotencyKey,
          })
        );
        if (created) {
          toast({ title: `Account ${created.code} created.`, variant: "success" });
        }
      }
      setModalOpen(false);
    } catch (err) {
      setErrorObj(err);
    }
  }

  async function handleConfirmDelete() {
    if (!deleteTarget) return;
    setErrorObj(null);
    try {
      await deleteMutation.mutateAsync({
        accountId: deleteTarget.id,
        expectedVersion: deleteTarget.version,
      });
      toast({ title: `Account ${deleteTarget.code} deleted.`, variant: "success" });
      setDeleteTarget(null);
    } catch (err) {
      setErrorObj(err);
      setDeleteTarget(null);
    }
  }

  const classificationLocked = Boolean(editing?.has_postings || editing?.is_system);

  return (
    <FinanceRouteGuard
      permission={FINANCE_PERMS.ACCOUNTS_READ}
      title="Chart of Accounts"
    >
      <div className="space-y-6">
        <Breadcrumbs
          items={[
            { label: "Finance", href: "/finance" },
            { label: "Chart of Accounts" },
          ]}
        />
        <PageHeader
          title="Chart of Accounts"
          description="Hierarchical general ledger accounts. Classification fields lock after posted journals exist."
          actions={
            canManage ? (
              <Button
                type="button"
                className="min-h-[44px] sm:min-h-0"
                onClick={openCreate}
              >
                <Plus className="mr-1.5 h-4 w-4" />
                New Account
              </Button>
            ) : null
          }
        />

        <FinanceFeedback
          error={errorObj}
          fallback="Failed to update account."
          onReload={() => {
            setErrorObj(null);
            setModalOpen(false);
            void accountsQuery.refetch();
          }}
        />

        <Card>
          <CardContent className="flex flex-wrap items-center gap-3 p-4">
            <div className="relative min-w-[200px] flex-1">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search code or account name..."
                aria-label="Search accounts"
                className="min-h-[44px] pl-9 sm:min-h-0"
              />
            </div>
            <Select
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value)}
              aria-label="Filter by account type"
              className="min-h-[44px] w-full sm:min-h-0 sm:w-44"
            >
              <option value="">All types</option>
              {ACCOUNT_TYPE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </Select>
          </CardContent>
        </Card>

        {accountsQuery.isLoading ? (
          <Skeleton className="h-64 w-full" />
        ) : accountsQuery.isError ? (
          <ErrorState
            title="Unable to load accounts"
            message={
              accountsQuery.error instanceof Error
                ? accountsQuery.error.message
                : "Failed to load Chart of Accounts."
            }
            onRetry={() => void accountsQuery.refetch()}
          />
        ) : hierarchicalRows.length === 0 ? (
          <EmptyState
            title="No accounts found"
            description="Initialize Finance GL with the SMB template or create your first account."
          />
        ) : (
          <Card>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[680px] text-left text-sm">
                <thead className="border-b border-border bg-surface-subtle text-xs font-medium uppercase tracking-wide text-muted-foreground">
                  <tr>
                    <th className="px-4 py-3">Account</th>
                    <th className="px-4 py-3">Type</th>
                    <th className="px-4 py-3">Normal</th>
                    <th className="px-4 py-3">Currency</th>
                    <th className="px-4 py-3">Status &amp; Flags</th>
                    {canManage ? (
                      <th className="px-4 py-3 text-right">Actions</th>
                    ) : null}
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {hierarchicalRows.map(({ account, depth }) => (
                    <tr
                      key={account.id}
                      className="hover:bg-surface-subtle/60"
                    >
                      <td className="px-4 py-3">
                        <div
                          className="flex flex-wrap items-center gap-2"
                          style={{ paddingLeft: `${Math.min(depth, 5) * 16}px` }}
                        >
                          <span className="font-mono text-xs font-semibold text-muted-foreground tabular-nums">
                            {account.code}
                          </span>
                          <span
                            className={
                              account.is_group
                                ? "font-semibold text-foreground"
                                : "text-foreground"
                            }
                          >
                            {account.name}
                          </span>
                        </div>
                      </td>
                      <td className="px-4 py-3 capitalize text-foreground">
                        {account.account_type}
                      </td>
                      <td className="px-4 py-3 capitalize text-muted-foreground">
                        {account.normal_balance}
                      </td>
                      <td className="px-4 py-3 tabular-nums text-muted-foreground">
                        {account.currency ?? "—"}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Badge variant={account.is_group ? "outline" : "teal"}>
                            {account.is_group ? "Group" : "Leaf"}
                          </Badge>
                          {account.is_contra ? (
                            <Badge variant="warning">Contra</Badge>
                          ) : null}
                          {account.is_system ? (
                            <Badge variant="secondary">
                              <Lock className="mr-1 h-3 w-3" />
                              System
                            </Badge>
                          ) : null}
                          {!account.is_active ? (
                            <Badge variant="danger">Inactive</Badge>
                          ) : null}
                          {account.has_postings ? (
                            <Badge variant="secondary">Posted</Badge>
                          ) : null}
                        </div>
                      </td>
                      {canManage ? (
                        <td className="px-4 py-3 text-right">
                          <div className="inline-flex items-center gap-1.5">
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              className="min-h-[44px] sm:min-h-0"
                              onClick={() => openEdit(account)}
                            >
                              <Edit3 className="h-3.5 w-3.5" />
                              <span className="ml-1">Edit</span>
                            </Button>
                            {!account.is_system && !account.has_postings ? (
                              <Button
                                type="button"
                                size="sm"
                                variant="danger"
                                className="min-h-[44px] sm:min-h-0"
                                aria-label={`Delete ${account.code}`}
                                onClick={() => setDeleteTarget(account)}
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </Button>
                            ) : null}
                          </div>
                        </td>
                      ) : null}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        )}

        <Modal
          open={modalOpen}
          onClose={() => setModalOpen(false)}
          title={editing ? `Edit Account ${editing.code}` : "Create Account"}
        >
          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
            <FinanceFeedback
              error={errorObj}
              fallback="Unable to save account."
              onReload={() => {
                setErrorObj(null);
                setModalOpen(false);
                void accountsQuery.refetch();
              }}
            />

            {classificationLocked ? (
              <div
                role="note"
                className="rounded-lg border border-warning-border bg-warning-subtle px-3 py-2 text-xs text-warning-subtle-foreground"
              >
                {editing?.is_system
                  ? "System account classification is permanently locked."
                  : "Classification fields are locked because posted journal entries exist for this account."}
              </div>
            ) : null}

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="acct-code">Code</Label>
                <Input
                  id="acct-code"
                  value={formCode}
                  onChange={(e) => setFormCode(e.target.value)}
                  disabled={Boolean(editing)}
                  required
                  placeholder="e.g. 5700"
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="acct-name">Name</Label>
                <Input
                  id="acct-name"
                  value={formName}
                  onChange={(e) => setFormName(e.target.value)}
                  required
                  placeholder="e.g. Travel Expense"
                  className="min-h-[44px] sm:min-h-0"
                />
              </div>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="acct-type">Account Type</Label>
                <Select
                  id="acct-type"
                  value={formType}
                  onChange={(e) => {
                    setFormType(e.target.value as AccountType);
                    setFormParentId("");
                  }}
                  disabled={classificationLocked}
                  className="min-h-[44px] sm:min-h-0"
                >
                  {ACCOUNT_TYPE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="acct-parent">Parent Group</Label>
                <Select
                  id="acct-parent"
                  value={formParentId}
                  onChange={(e) => setFormParentId(e.target.value)}
                  className="min-h-[44px] sm:min-h-0"
                >
                  <option value="">(Root account)</option>
                  {compatibleParents.map((g) => (
                    <option key={g.id} value={g.id}>
                      {g.code} — {g.name}
                    </option>
                  ))}
                </Select>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-3">
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={formIsGroup}
                  disabled={classificationLocked}
                  onChange={(e) => setFormIsGroup(e.target.checked)}
                />
                Group header
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={formIsContra}
                  disabled={classificationLocked}
                  onChange={(e) => setFormIsContra(e.target.checked)}
                />
                Contra account
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={formIsActive}
                  disabled={Boolean(editing?.is_system)}
                  onChange={(e) => setFormIsActive(e.target.checked)}
                />
                Active
              </label>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="acct-subtype">Subtype (optional)</Label>
              <Input
                id="acct-subtype"
                value={formSubtype}
                onChange={(e) => setFormSubtype(e.target.value)}
                placeholder="e.g. operating_expense"
                className="min-h-[44px] sm:min-h-0"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="acct-desc">Description (optional)</Label>
              <Input
                id="acct-desc"
                value={formDescription}
                onChange={(e) => setFormDescription(e.target.value)}
                className="min-h-[44px] sm:min-h-0"
              />
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <Button
                type="button"
                variant="outline"
                className="min-h-[44px] sm:min-h-0"
                onClick={() => setModalOpen(false)}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                className="min-h-[44px] sm:min-h-0"
                disabled={createMutation.isPending || updateMutation.isPending}
              >
                {editing ? "Save Changes" : "Create Account"}
              </Button>
            </div>
          </form>
        </Modal>

        <ConfirmDialog
          open={Boolean(deleteTarget)}
          onClose={() => setDeleteTarget(null)}
          onConfirm={() => void handleConfirmDelete()}
          title={`Delete account ${deleteTarget?.code ?? ""}?`}
          description="Only unused, childless, non-system accounts can be soft-deleted."
          confirmLabel="Delete Account"
          variant="danger"
          loading={deleteMutation.isPending}
        />
      </div>
    </FinanceRouteGuard>
  );
}
