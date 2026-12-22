"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Building2, GitBranch, Plus } from "lucide-react";
import { useState, type FormEvent } from "react";

import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { FINANCE_MONTH_OPTIONS } from "@/components/finance/finance-helpers";
import { InventoryGlCutoverCard } from "@/components/finance/inventory-gl-cutover";
import { TaxGstPolicyCard } from "@/components/finance/tax-gst-policy-card";
import { AUTH_QUERY_KEY, useAuth } from "@/hooks/use-auth";
import {
  useOrganizationSettings,
  useUpdateOrganizationSettings,
} from "@/hooks/use-inventory";
import { ApiClientError } from "@/services/api-client";
import { createBranch, createOrganization, listBranches } from "@/services/platform";
import { toast } from "@/stores/toast-store";

const slugPattern = "[a-z0-9][a-z0-9\\-]*";
const slugErrorMessage = "Use 2 to 100 lowercase letters, digits, or hyphens. Start with a letter or digit.";

export default function OrganizationsSettingsPage() {
  const queryClient = useQueryClient();
  const { context, hasPermission } = useAuth();
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [invalidSlug, setInvalidSlug] = useState(false);
  const [industry, setIndustry] = useState("");
  const [branchCode, setBranchCode] = useState("");
  const [branchName, setBranchName] = useState("");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState("");
  const [toleranceDraft, setToleranceDraft] = useState<string | null>(null);
  const [confirmSelfApprovalOpen, setConfirmSelfApprovalOpen] = useState(false);
  const [fyStartMonthDraft, setFyStartMonthDraft] = useState<string | null>(null);
  const [confirmSelfPostingOpen, setConfirmSelfPostingOpen] = useState(false);

  const canReadBranches = hasPermission("organizations:branches:read");
  const canManageBranches = hasPermission("organizations:branches:manage");
  const canManageOrgSettings = hasPermission("organizations:settings:update");

  const branchesQuery = useQuery({
    queryKey: ["organizations", "branches", context?.active_organization?.id],
    queryFn: listBranches,
    enabled: Boolean(context?.active_organization?.id && canReadBranches),
  });
  const orgSettingsQuery = useOrganizationSettings(canManageOrgSettings);
  const updateOrgSettingsMutation = useUpdateOrganizationSettings();

  const createOrgMutation = useMutation({
    mutationFn: createOrganization,
    onSuccess: async () => {
      setName("");
      setSlug("");
      setIndustry("");
      setErrorMessage(null);
      setStatusMessage("Organization created.");
      toast({ title: "Organization created.", variant: "success" });
      await queryClient.invalidateQueries({ queryKey: AUTH_QUERY_KEY });
      await queryClient.invalidateQueries({ queryKey: ["organizations", "branches"] });
    },
    onError: (err) => {
      setErrorMessage(
        err instanceof ApiClientError ? err.message : "Failed to create organization."
      );
    },
  });

  const createBranchMutation = useMutation({
    mutationFn: createBranch,
    onSuccess: async () => {
      setBranchCode("");
      setBranchName("");
      setErrorMessage(null);
      setStatusMessage("Branch added.");
      toast({ title: "Branch added.", variant: "success" });
      await queryClient.invalidateQueries({ queryKey: ["organizations", "branches"] });
    },
    onError: (err) => {
      setErrorMessage(err instanceof ApiClientError ? err.message : "Failed to create branch.");
    },
  });

  function handleCreateOrg(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (slug.length < 2 || slug.length > 100 || !new RegExp(`^${slugPattern}$`, "v").test(slug)) {
      setInvalidSlug(true);
      return;
    }
    createOrgMutation.mutate({
      name,
      slug,
      industry: industry || null,
    });
  }

  function handleCreateBranch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    createBranchMutation.mutate({
      code: branchCode,
      name: branchName,
    });
  }

  async function handleToggleAllowNegativeStock() {
    if (!orgSettingsQuery.data) return;
    setErrorMessage(null);
    const nextValue = !orgSettingsQuery.data.allow_negative_stock;
    try {
      await updateOrgSettingsMutation.mutateAsync({
        allow_negative_stock: nextValue,
      });
      const message = nextValue
        ? "Allowed negative stock balances."
        : "Disabled negative stock balances; short orders are now blocked.";
      setStatusMessage(message);
      toast({ title: message, variant: "success" });
    } catch (err) {
      setErrorMessage(
        err instanceof ApiClientError
          ? err.message
          : "Failed to update organization inventory policy."
      );
    }
  }

  async function handleToggleSelfApproval(nextValue: boolean) {
    setErrorMessage(null);
    try {
      await updateOrgSettingsMutation.mutateAsync({
        allow_self_approval_procurement: nextValue,
      });
      const message = nextValue
        ? "Enabled procurement self-approval; creators can approve their own PRs/POs."
        : "Enforced segregation of duties for procurement approvals.";
      setStatusMessage(message);
      setConfirmSelfApprovalOpen(false);
      toast({ title: message, variant: "success" });
    } catch (err) {
      setConfirmSelfApprovalOpen(false);
      setErrorMessage(
        err instanceof ApiClientError
          ? err.message
          : "Failed to update procurement self-approval policy."
      );
    }
  }

  async function handleSaveTolerance(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!orgSettingsQuery.data) return;
    setErrorMessage(null);
    const raw = (
      toleranceDraft ?? orgSettingsQuery.data.default_over_receipt_tolerance_pct
    ).trim();
    try {
      await updateOrgSettingsMutation.mutateAsync({
        default_over_receipt_tolerance_pct: raw,
      });
      setToleranceDraft(null);
      const message = `Updated default over-receipt tolerance to ${raw}%.`;
      setStatusMessage(message);
      toast({ title: message, variant: "success" });
    } catch (err) {
      setErrorMessage(
        err instanceof ApiClientError
          ? err.message
          : "Failed to update default over-receipt tolerance."
      );
    }
  }

  async function handleToggleSelfPosting(nextValue: boolean) {
    setErrorMessage(null);
    try {
      await updateOrgSettingsMutation.mutateAsync({
        allow_self_posting_journal: nextValue,
      });
      const message = nextValue
        ? "Enabled journal self-posting; creators can post their own draft journals."
        : "Enforced segregation of duties for journal posting.";
      setStatusMessage(message);
      setConfirmSelfPostingOpen(false);
      toast({ title: message, variant: "success" });
    } catch (err) {
      setConfirmSelfPostingOpen(false);
      setErrorMessage(
        err instanceof ApiClientError
          ? err.message
          : "Failed to update journal self-posting policy."
      );
    }
  }

  async function handleSaveFyStartMonth(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!orgSettingsQuery.data) return;
    setErrorMessage(null);
    const nextMonth = Number(
      fyStartMonthDraft ?? String(orgSettingsQuery.data.fiscal_year_start_month)
    );
    try {
      await updateOrgSettingsMutation.mutateAsync({
        fiscal_year_start_month: nextMonth,
      });
      setFyStartMonthDraft(null);
      const message = `Updated fiscal year start month to ${nextMonth}.`;
      setStatusMessage(message);
      toast({ title: message, variant: "success" });
    } catch (err) {
      setErrorMessage(
        err instanceof ApiClientError
          ? err.message
          : "Failed to update fiscal year start month."
      );
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Overview", href: "/dashboard" },
              { label: "Organizations" },
            ]}
          />
        }
        title="Organizations & Branches"
        description="Create tenant workspaces and manage branches in your active organization."
      />

      {statusMessage ? (
        <p className="sr-only" role="status">
          {statusMessage}
        </p>
      ) : null}

      {errorMessage ? (
        <ErrorState
          title=""
          message={errorMessage}
          onRetry={() => setErrorMessage(null)}
          retryLabel="Dismiss"
        />
      ) : null}

      <div className="grid min-w-0 grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Create Organization</CardTitle>
            <CardDescription>
              Provisions a tenant with isolated RLS context, default settings, HQ branch, and RBAC roles.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleCreateOrg} className="space-y-4">
              <div className="min-w-0 space-y-1.5">
                <Label htmlFor="orgName">Organization Name</Label>
                <Input
                  id="orgName"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Acme Manufacturing"
                  required
                />
              </div>
              <div className="min-w-0 space-y-1.5">
                <Label htmlFor="orgSlug">Slug</Label>
                <Input
                  id="orgSlug"
                  value={slug}
                  onChange={(e) => {
                    setSlug(e.target.value);
                    setInvalidSlug(false);
                  }}
                  onInvalid={() => setInvalidSlug(true)}
                  placeholder="acme-manufacturing"
                  pattern={slugPattern}
                  minLength={2}
                  maxLength={100}
                  aria-invalid={invalidSlug}
                  aria-describedby={invalidSlug ? "orgSlugError" : undefined}
                  required
                />
                {invalidSlug && (
                  <p id="orgSlugError" className="text-xs font-medium text-destructive" role="alert">
                    {slugErrorMessage}
                  </p>
                )}
              </div>
              <div className="min-w-0 space-y-1.5">
                <Label htmlFor="orgIndustry">Industry (optional)</Label>
                <Input
                  id="orgIndustry"
                  value={industry}
                  onChange={(e) => setIndustry(e.target.value)}
                  placeholder="Manufacturing"
                />
              </div>
              <Button type="submit" disabled={createOrgMutation.isPending}>
                <Plus className="h-4 w-4" aria-hidden="true" />
                <span>{createOrgMutation.isPending ? "Creating..." : "Create Organization"}</span>
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle>Your Memberships</CardTitle>
                <CardDescription>Organizations linked to your global account.</CardDescription>
              </div>
              <Badge variant="outline">{(context?.organizations ?? []).length} total</Badge>
            </div>
          </CardHeader>
          <CardContent className="space-y-3">
            {(context?.organizations ?? []).length === 0 ? (
              <EmptyState
                title="No active organization memberships yet"
                description="Create an organization or accept an invitation."
                icon={<Building2 className="h-5 w-5" />}
              />
            ) : (
              context?.organizations.map((org) => (
                <div
                  key={org.id}
                  className="flex flex-wrap items-start justify-between gap-2 rounded-lg border border-border bg-surface-subtle p-3.5 text-sm"
                >
                  <div className="min-w-0 break-words">
                    <p className="font-medium text-foreground">{org.name}</p>
                    <p className="font-mono text-xs text-muted-foreground">{org.slug}</p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge variant="outline">{org.status}</Badge>
                    {context.active_organization?.id === org.id ? (
                      <Badge variant="success">Active</Badge>
                    ) : null}
                  </div>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>

      {context?.active_organization && canReadBranches ? (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle>Branches ({context.active_organization.name})</CardTitle>
                <CardDescription>Locations belonging to the active tenant.</CardDescription>
              </div>
              {branchesQuery.data?.items ? (
                <Badge variant="outline">{branchesQuery.data.items.length} branches</Badge>
              ) : null}
            </div>
          </CardHeader>
          <CardContent className="space-y-5">
            {branchesQuery.isLoading ? (
              <div
                className="grid grid-cols-1 gap-3 md:grid-cols-2"
                aria-busy="true"
                aria-label="Loading branches"
              >
                <p className="sr-only">Loading branches…</p>
                <Skeleton className="h-16 w-full" />
                <Skeleton className="h-16 w-full" />
              </div>
            ) : branchesQuery.isError ? (
              <ErrorState
                title=""
                message={
                  branchesQuery.error instanceof Error
                    ? branchesQuery.error.message
                    : "Unable to load branches."
                }
                onRetry={() => void branchesQuery.refetch()}
                retryLabel="Retry"
              />
            ) : (branchesQuery.data?.items ?? []).length === 0 ? (
              <EmptyState
                title="No branches defined"
                description="Add a branch below to organize physical or regional locations."
                icon={<GitBranch className="h-5 w-5" />}
              />
            ) : (
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {(branchesQuery.data?.items ?? []).map((branch) => (
                  <div
                    key={branch.id}
                    className="flex flex-wrap items-start justify-between gap-2 rounded-lg border border-border bg-surface-subtle p-3.5 text-sm"
                  >
                    <div className="min-w-0 break-words">
                      <p className="font-medium text-foreground">{branch.name}</p>
                      <p className="font-mono text-xs text-muted-foreground">Code: {branch.code}</p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {branch.is_headquarters ? <Badge variant="secondary">HQ</Badge> : null}
                      <Badge variant={branch.is_active ? "success" : "secondary"}>
                        {branch.is_active ? "Active" : "Inactive"}
                      </Badge>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {canManageBranches ? (
              <form
                onSubmit={handleCreateBranch}
                className="grid grid-cols-1 gap-3 border-t border-border pt-4 sm:grid-cols-2 sm:items-end lg:grid-cols-3 [&>div]:min-w-0"
              >
                <div className="space-y-1.5">
                  <Label htmlFor="branchCode">Branch Code</Label>
                  <Input
                    id="branchCode"
                    value={branchCode}
                    onChange={(e) => setBranchCode(e.target.value)}
                    placeholder="WEST-01"
                    required
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="branchName">Branch Name</Label>
                  <Input
                    id="branchName"
                    value={branchName}
                    onChange={(e) => setBranchName(e.target.value)}
                    placeholder="West Coast Hub"
                    required
                  />
                </div>
                <Button type="submit" disabled={createBranchMutation.isPending}>
                  <Plus className="h-4 w-4" aria-hidden="true" />
                  <span>Add Branch</span>
                </Button>
              </form>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      {context?.active_organization && canManageOrgSettings ? (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle>
                  Inventory Policy ({context.active_organization.name})
                </CardTitle>
                <CardDescription>
                  Organization-wide fulfillment and stock reservation enforcement rules.
                </CardDescription>
              </div>
              {orgSettingsQuery.data ? (
                <Badge
                  variant={
                    orgSettingsQuery.data.allow_negative_stock
                      ? "warning"
                      : "success"
                  }
                >
                  {orgSettingsQuery.data.allow_negative_stock
                    ? "Negative stock allowed"
                    : "Strict stock check"}
                </Badge>
              ) : null}
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <div
              role="note"
              className="flex items-start gap-2.5 rounded-lg border border-danger-border bg-danger-subtle p-3.5 text-sm text-danger-subtle-foreground"
            >
              <AlertTriangle
                className="mt-0.5 h-4 w-4 shrink-0"
                aria-hidden="true"
              />
              <p>
                <strong>Warning:</strong> Enabling{" "}
                <code>allow_negative_stock</code> permits confirming sales orders
                and posting stock reductions even when warehouse available
                quantity is zero or short, which can oversell inventory and produce
                negative balances. Turn this off once opening stock is loaded.
              </p>
            </div>

            {orgSettingsQuery.isLoading ? (
              <Skeleton className="h-12 w-full" />
            ) : orgSettingsQuery.isError ? (
              <ErrorState
                title=""
                message={
                  orgSettingsQuery.error instanceof Error
                    ? orgSettingsQuery.error.message
                    : "Unable to load organization settings."
                }
                onRetry={() => void orgSettingsQuery.refetch()}
                retryLabel="Retry"
              />
            ) : orgSettingsQuery.data ? (
              <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-border bg-surface-subtle p-4">
                <div className="min-w-0 space-y-0.5">
                  <p className="text-sm font-medium text-foreground">
                    Allow negative stock
                  </p>
                  <p className="text-xs text-muted-foreground">
                    When disabled, order confirmation rejects with HTTP 409 and lists
                    the short products.
                  </p>
                </div>
                <Button
                  type="button"
                  role="switch"
                  aria-checked={orgSettingsQuery.data.allow_negative_stock}
                  variant={
                    orgSettingsQuery.data.allow_negative_stock
                      ? "danger"
                      : "outline"
                  }
                  disabled={updateOrgSettingsMutation.isPending}
                  onClick={() => void handleToggleAllowNegativeStock()}
                >
                  {updateOrgSettingsMutation.isPending
                    ? "Updating..."
                    : orgSettingsQuery.data.allow_negative_stock
                      ? "Disable negative stock"
                      : "Enable negative stock"}
                </Button>
              </div>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      {context?.active_organization && canManageOrgSettings ? (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle>
                  Procurement Policy ({context.active_organization.name})
                </CardTitle>
                <CardDescription>
                  Segregation of duties and default receiving tolerance rules for requisitions, orders, and receipts.
                </CardDescription>
              </div>
              {orgSettingsQuery.data ? (
                  <Badge
                    variant={
                      orgSettingsQuery.data.allow_self_approval_procurement
                        ? "warning"
                        : "success"
                    }
                  >
                    {orgSettingsQuery.data.allow_self_approval_procurement
                      ? "Self-approval allowed"
                      : "Segregation enforced"}
                  </Badge>
              ) : null}
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <div
              role="note"
              className="flex items-start gap-2.5 rounded-lg border border-warning-border bg-warning-subtle p-3.5 text-sm text-warning-subtle-foreground"
            >
              <AlertTriangle
                className="mt-0.5 h-4 w-4 shrink-0"
                aria-hidden="true"
              />
              <p>
                <strong>Segregation warning:</strong> Keeping{" "}
                <code>allow_self_approval_procurement</code> disabled prevents
                requisitioners and PO creators from approving their own documents
                (even for single-admin workspaces). Enabling this overrides
                four-eyes approval control and is permanently recorded in the audit log.
              </p>
            </div>

            {orgSettingsQuery.isLoading ? (
              <Skeleton className="h-24 w-full" />
            ) : orgSettingsQuery.isError ? (
              <ErrorState
                title=""
                message={
                  orgSettingsQuery.error instanceof Error
                    ? orgSettingsQuery.error.message
                    : "Unable to load procurement policy."
                }
                onRetry={() => void orgSettingsQuery.refetch()}
                retryLabel="Retry"
              />
            ) : orgSettingsQuery.data ? (
              <div className="space-y-4">
                <form
                  onSubmit={(event) => void handleSaveTolerance(event)}
                  className="flex flex-wrap items-end justify-between gap-4 rounded-lg border border-border bg-surface-subtle p-4"
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <Label htmlFor="procurement-tolerance">
                      Default over-receipt tolerance (%)
                    </Label>
                    <p className="text-xs text-muted-foreground">
                      Applied to new purchase order lines (0 to 100%).
                    </p>
                  </div>
                  <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
                    <Input
                      id="procurement-tolerance"
                      type="number"
                      min="0"
                      max="100"
                      step="0.01"
                    value={
                      toleranceDraft ??
                      orgSettingsQuery.data.default_over_receipt_tolerance_pct ??
                      "0.00"
                    }
                      onChange={(e) => setToleranceDraft(e.target.value)}
                      className="w-28"
                      required
                    />
                    <Button
                      type="submit"
                      variant="outline"
                      disabled={updateOrgSettingsMutation.isPending}
                    >
                      Save tolerance
                    </Button>
                  </div>
                </form>

                <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-border bg-surface-subtle p-4">
                  <div className="min-w-0 space-y-0.5">
                    <p className="text-sm font-medium text-foreground">
                      Allow procurement self-approval
                    </p>
                    <p className="text-xs text-muted-foreground">
                      When disabled, creators and requesters receive HTTP 403 if they attempt to approve their own document.
                    </p>
                  </div>
                  <Button
                    type="button"
                    role="switch"
                    aria-checked={Boolean(
                      orgSettingsQuery.data.allow_self_approval_procurement
                    )}
                    variant={
                      orgSettingsQuery.data.allow_self_approval_procurement
                        ? "danger"
                        : "outline"
                    }
                    disabled={updateOrgSettingsMutation.isPending}
                    onClick={() => {
                      if (orgSettingsQuery.data?.allow_self_approval_procurement) {
                        void handleToggleSelfApproval(false);
                      } else {
                        setConfirmSelfApprovalOpen(true);
                      }
                    }}
                  >
                    {updateOrgSettingsMutation.isPending
                      ? "Updating..."
                      : orgSettingsQuery.data.allow_self_approval_procurement
                        ? "Disable self-approval"
                        : "Enable self-approval"}
                  </Button>
                </div>
              </div>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      <ConfirmDialog
        open={confirmSelfApprovalOpen}
        onClose={() => setConfirmSelfApprovalOpen(false)}
        onConfirm={() => void handleToggleSelfApproval(true)}
        title="Enable procurement self-approval?"
        description="This lets users (including single admins) approve requisitions and purchase orders they created themselves. Changes take effect immediately and are audited."
        confirmLabel="Enable self-approval"
        variant="danger"
        loading={updateOrgSettingsMutation.isPending}
      />

      {canManageOrgSettings ? (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <CardTitle>Finance Policy</CardTitle>
                <CardDescription>
                  Functional GL currency, fiscal year start month, accrual basis, and journal posting segregation of duties.
                </CardDescription>
              </div>
              {orgSettingsQuery.data ? (
                <Badge
                  variant={
                    orgSettingsQuery.data.allow_self_posting_journal
                      ? "warning"
                      : "success"
                  }
                >
                  {orgSettingsQuery.data.allow_self_posting_journal
                    ? "Self-posting allowed"
                    : "SoD enforced"}
                </Badge>
              ) : null}
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <div
              role="note"
              className="flex items-start gap-2.5 rounded-lg border border-warning-border bg-warning-subtle p-3.5 text-sm text-warning-subtle-foreground"
            >
              <AlertTriangle
                className="mt-0.5 h-4 w-4 shrink-0"
                aria-hidden="true"
              />
              <p>
                <strong>Segregation warning:</strong> Keeping{" "}
                <code>allow_self_posting_journal</code> disabled prevents
                journal creators from posting their own entries. Enabling this
                overrides four-eyes GL control and is recorded in the audit log.
              </p>
            </div>

            {orgSettingsQuery.isLoading ? (
              <Skeleton className="h-24 w-full" />
            ) : orgSettingsQuery.data ? (
              <div className="space-y-4">
                <div className="grid gap-4 rounded-lg border border-border bg-surface-subtle p-4 sm:grid-cols-3">
                  <div>
                    <p className="text-xs text-muted-foreground">Functional GL Currency</p>
                    <p className="mt-1 text-sm font-semibold text-foreground tabular-nums">
                      {orgSettingsQuery.data.gl_functional_currency ?? "Not initialized"}
                    </p>
                    <p className="text-xs text-muted-foreground">
                      Locked via initialization; cannot change after posted journals exist.
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-muted-foreground">Accounting Basis</p>
                    <p className="mt-1 text-sm font-semibold capitalize text-foreground">
                      {orgSettingsQuery.data.accounting_basis}
                    </p>
                    <p className="text-xs text-muted-foreground">
                      Accrual only (cash basis is rejected).
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-muted-foreground">GL Posting Status</p>
                    <p className="mt-1 text-sm font-semibold text-foreground">
                      {orgSettingsQuery.data.gl_posting_enabled
                        ? "Initialized & Active"
                        : "Not Initialized"}
                    </p>
                  </div>
                </div>

                <form
                  onSubmit={(event) => void handleSaveFyStartMonth(event)}
                  className="flex flex-wrap items-end justify-between gap-4 rounded-lg border border-border bg-surface-subtle p-4"
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <Label htmlFor="finance-fy-start-month">
                      Fiscal year start month
                    </Label>
                    <p className="text-xs text-muted-foreground">
                      {orgSettingsQuery.data.gl_initialized_at
                        ? "Locked after Finance initialization / fiscal year creation."
                        : "Choose January (1) or April (4), or any month 1–12 before creating fiscal years."}
                    </p>
                  </div>
                  <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
                    <Select
                      id="finance-fy-start-month"
                      value={
                        fyStartMonthDraft ??
                        String(orgSettingsQuery.data.fiscal_year_start_month)
                      }
                      onChange={(e) => setFyStartMonthDraft(e.target.value)}
                      disabled={Boolean(orgSettingsQuery.data.gl_initialized_at)}
                      className="min-h-[44px] w-48 sm:min-h-0"
                    >
                      {FINANCE_MONTH_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </Select>
                    <Button
                      type="submit"
                      variant="outline"
                      className="min-h-[44px] sm:min-h-0"
                      disabled={
                        updateOrgSettingsMutation.isPending ||
                        Boolean(orgSettingsQuery.data.gl_initialized_at)
                      }
                    >
                      Save month
                    </Button>
                  </div>
                </form>

                <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-border bg-surface-subtle p-4">
                  <div className="min-w-0 space-y-0.5">
                    <p className="text-sm font-medium text-foreground">
                      Allow journal self-posting
                    </p>
                    <p className="text-xs text-muted-foreground">
                      When disabled, journal creators receive HTTP 403 if they attempt to post their own draft entry.
                    </p>
                  </div>
                  <Button
                    type="button"
                    role="switch"
                    aria-checked={Boolean(
                      orgSettingsQuery.data.allow_self_posting_journal
                    )}
                    variant={
                      orgSettingsQuery.data.allow_self_posting_journal
                        ? "danger"
                        : "outline"
                    }
                    className="min-h-[44px] sm:min-h-0"
                    disabled={updateOrgSettingsMutation.isPending}
                    onClick={() => {
                      if (orgSettingsQuery.data?.allow_self_posting_journal) {
                        void handleToggleSelfPosting(false);
                      } else {
                        setConfirmSelfPostingOpen(true);
                      }
                    }}
                  >
                    {updateOrgSettingsMutation.isPending
                      ? "Updating..."
                      : orgSettingsQuery.data.allow_self_posting_journal
                        ? "Disable self-posting"
                        : "Enable self-posting"}
                  </Button>
                </div>
              </div>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      <InventoryGlCutoverCard />

      {canManageOrgSettings && orgSettingsQuery.data ? (
        <TaxGstPolicyCard
          key={orgSettingsQuery.data.updated_at ?? orgSettingsQuery.data.id}
          settings={orgSettingsQuery.data}
          saving={updateOrgSettingsMutation.isPending}
          onUpdate={(payload) => updateOrgSettingsMutation.mutateAsync(payload)}
        />
      ) : null}

      <ConfirmDialog
        open={confirmSelfPostingOpen}
        onClose={() => setConfirmSelfPostingOpen(false)}
        onConfirm={() => void handleToggleSelfPosting(true)}
        title="Enable journal self-posting?"
        description="This lets users (including single admins) post draft journal entries they created themselves. Changes take effect immediately and are recorded in the audit log."
        confirmLabel="Enable self-posting"
        variant="danger"
        loading={updateOrgSettingsMutation.isPending}
      />
    </div>
  );
}
