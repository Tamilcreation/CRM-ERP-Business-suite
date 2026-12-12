"use client";

import { ArrowRightLeft, Lock, Pencil, Trash2, UserCheck } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { RecordTimelinePanel } from "@/components/crm/record-timeline-panel";
import { useRef, useState, type FormEvent } from "react";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { DealFeedback } from "@/components/crm/deal-feedback";
import { DealValueFields, PipelineFields } from "@/components/crm/deal-fields";
import { CrmStatusBadge, CrmTagChip } from "@/components/crm/status-badge";
import { PageHeader } from "@/components/layout/page-header";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import {
  useAccounts,
  useAttachTag,
  useBulkReassignOwnership,
  useClaimLead,
  useConvertLead,
  useCrmOwners,
  useCrmTags,
  useDeleteLead,
  useDetachTag,
  useEntityTags,
  useLead,
  useLeadSources,
} from "@/hooks/use-crm";
import { usePipelines } from "@/hooks/use-deals";
import { ApiClientError } from "@/services/api-client";
import { parseCrmApiError } from "@/services/crm";
import { toast } from "@/stores/toast-store";
import type { LeadConvertPayload } from "@/types/crm";

function ConversionDealFields() {
  const pipelines = usePipelines(true);
  return (
    <fieldset className="space-y-3 rounded-md border border-border bg-surface-subtle p-3.5">
      <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        Deal details
      </legend>
      <DealFeedback error={pipelines.error} />
      <PipelineFields pipelines={pipelines.data ?? []} required={false} />
      <DealValueFields optionalTitle />
    </fieldset>
  );
}

function createIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `idem-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export default function CrmLeadDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const leadId = typeof params?.id === "string" ? params.id : "";

  const { context, hasPermission } = useAuth();

  const canRead = hasPermission("crm:leads:read");
  const canUpdate = hasPermission("crm:leads:update");
  const canDelete = hasPermission("crm:leads:delete");
  const canClaim = hasPermission("crm:leads:claim");
  const canAssign = hasPermission("crm:leads:assign");
  const canConvert = hasPermission("crm:leads:convert");
  const canReadAccounts = hasPermission("crm:accounts:read");
  const canCreateDeal = hasPermission("crm:deals:create");

  const leadQuery = useLead(leadId, Boolean(leadId && canRead));
  const sourcesQuery = useLeadSources(true, canRead);
  const entityTagsQuery = useEntityTags("lead", leadId, Boolean(leadId && canRead));
  const allTagsQuery = useCrmTags(canRead && canUpdate);
  const accountsQuery = useAccounts({ limit: 100, offset: 0 }, canRead && canReadAccounts);
  const ownersQuery = useCrmOwners(canRead);

  const claimMutation = useClaimLead();
  const deleteMutation = useDeleteLead();
  const reassignMutation = useBulkReassignOwnership();
  const convertMutation = useConvertLead(leadId);
  const attachTagMutation = useAttachTag();
  const detachTagMutation = useDetachTag();

  const [assignTargetId, setAssignTargetId] = useState("");
  const [selectedTagId, setSelectedTagId] = useState("");
  const [existingAccountId, setExistingAccountId] = useState("");
  const [accountNameOverride, setAccountNameOverride] = useState("");
  const [contactIsPrimary, setContactIsPrimary] = useState(true);
  const [createDeal, setCreateDeal] = useState(false);
  const [convertedDealId, setConvertedDealId] = useState<string | null>(null);
  const [showConvertModal, setShowConvertModal] = useState(false);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);

  const [pageError, setPageError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [convertFeedback, setConvertFeedback] = useState<{
    kind: "warning" | "error";
    text: string;
  } | null>(null);
  const [convertMismatch, setConvertMismatch] = useState(false);

  // Maintain one Idempotency-Key per user convert intent so retries reuse it.
  const idempotencyRef = useRef<{ key: string; payloadSignature: string } | null>(null);

  const lead = leadQuery.data;
  const isConverted = lead?.status === "converted";
  const isUnqualified = lead?.status === "unqualified";
  const myMembershipId = context?.active_organization?.membership_id ?? "";

  const sourceName = lead?.source_id
    ? (sourcesQuery.data?.find((s) => s.id === lead.source_id)?.name ?? lead.source_id)
    : "—";

  const ownerMap = new Map(
    (ownersQuery.data ?? []).map((owner) => [owner.id, owner.display_name])
  );

  function ownerLabel(ownerId: string | null): string {
    if (!ownerId) return "Unassigned";
    if (ownerId === myMembershipId) return "Me";
    return ownerMap.get(ownerId) ?? ownerId;
  }

  function buildConvertPayload(form: HTMLFormElement): LeadConvertPayload {
    const data = new FormData(form);
    const field = (name: string) => String(data.get(name) ?? "").trim() || undefined;
    return {
      ...(createDeal && canCreateDeal
        ? {
            create_deal: true,
            deal: {
              title: field("title"),
              pipeline_id: field("pipeline_id"),
              stage_id: field("stage_id"),
              amount: field("amount"),
              currency: field("currency"),
              expected_close_date: field("expected_close_date"),
            },
          }
        : {}),
      existing_account_id: existingAccountId || null,
      account_name: accountNameOverride.trim() || null,
      contact_is_primary: contactIsPrimary,
    };
  }

  function getOrReuseIdempotencyKey(payload: LeadConvertPayload): string {
    const signature = JSON.stringify(payload);
    if (idempotencyRef.current?.payloadSignature !== signature) {
      idempotencyRef.current = {
        key: createIdempotencyKey(),
        payloadSignature: signature,
      };
    }
    return idempotencyRef.current.key;
  }

  function resetIdempotencyKey() {
    idempotencyRef.current = null;
    setConvertMismatch(false);
    setConvertFeedback(null);
  }

  async function handleClaim() {
    if (!lead) return;
    setPageError(null);
    setStatusMessage(null);
    try {
      await claimMutation.mutateAsync(lead.id);
      const msg = "Lead claimed and assigned to you.";
      setStatusMessage(msg);
      toast({ title: msg, variant: "success" });
    } catch (error) {
      setPageError(parseCrmApiError(error, "Unable to claim lead.").summary);
    }
  }

  async function handleAssign(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!lead || !assignTargetId) return;
    setPageError(null);
    setStatusMessage(null);
    try {
      await reassignMutation.mutateAsync({
        entity_type: "lead",
        entity_ids: [lead.id],
        target_owner_membership_id: assignTargetId,
      });
      setAssignTargetId("");
      const msg = "Lead owner updated.";
      setStatusMessage(msg);
      toast({ title: msg, variant: "success" });
    } catch (error) {
      setPageError(parseCrmApiError(error, "Unable to reassign lead.").summary);
    }
  }

  async function handleAttachTag(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!lead || !selectedTagId) return;
    setPageError(null);
    setStatusMessage(null);
    try {
      await attachTagMutation.mutateAsync({
        entity_type: "lead",
        entity_id: lead.id,
        tag_id: selectedTagId,
      });
      setSelectedTagId("");
      const msg = "Tag attached to lead.";
      setStatusMessage(msg);
      toast({ title: msg, variant: "success" });
    } catch (error) {
      setPageError(parseCrmApiError(error, "Unable to attach tag.").summary);
    }
  }

  async function handleDetachTag(tagId: string) {
    if (!lead) return;
    setPageError(null);
    setStatusMessage(null);
    try {
      await detachTagMutation.mutateAsync({
        entity_type: "lead",
        entity_id: lead.id,
        tag_id: tagId,
      });
      const msg = "Tag removed from lead.";
      setStatusMessage(msg);
      toast({ title: msg, variant: "success" });
    } catch (error) {
      setPageError(parseCrmApiError(error, "Unable to remove tag.").summary);
    }
  }

  async function handleDelete() {
    if (!lead) return;
    setPageError(null);
    setStatusMessage(null);
    try {
      await deleteMutation.mutateAsync(lead.id);
      setConfirmDeleteOpen(false);
      toast({ title: "Lead deleted.", variant: "success" });
      router.push("/crm/leads");
    } catch (error) {
      setConfirmDeleteOpen(false);
      setPageError(parseCrmApiError(error, "Unable to delete lead.").summary);
    }
  }

  async function handleConvert(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!lead) return;
    setConvertFeedback(null);
    setPageError(null);
    setStatusMessage(null);
    setConvertMismatch(false);

    const payload = buildConvertPayload(event.currentTarget);
    const idempotencyKey = getOrReuseIdempotencyKey(payload);

    try {
      const response = await convertMutation.mutateAsync({
        payload,
        idempotencyKey,
      });
      idempotencyRef.current = null;
      setConvertedDealId(response.deal?.id ?? response.lead.converted_deal_id ?? null);
      setShowConvertModal(false);
      const msg = `Lead converted cleanly. Linked company "${response.account.name}" and contact "${response.contact.first_name} ${response.contact.last_name}".`;
      setStatusMessage(msg);
      toast({ title: "Lead converted", description: msg, variant: "success" });
    } catch (error) {
      if (error instanceof ApiClientError && error.status === 409) {
        setConvertFeedback({ kind: "warning", text: error.message });
        return;
      }
      if (error instanceof ApiClientError && error.status === 422) {
        setConvertMismatch(true);
        setConvertFeedback({ kind: "error", text: error.message });
        return;
      }
      setConvertFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Lead conversion failed.").summary,
      });
    }
  }

  const fullName = lead ? `${lead.first_name} ${lead.last_name}` : "Lead Details";
  const resolvedDealId = lead?.converted_deal_id ?? convertedDealId;

  return (
    <CrmRouteGuard permission="crm:leads:read" title="Lead Details">
      <div className="space-y-6">
        <PageHeader
          breadcrumbs={
            <Breadcrumbs
              items={[
                { label: "CRM", href: "/crm/deals" },
                { label: "Leads", href: "/crm/leads" },
                { label: "Details" },
              ]}
            />
          }
          title={fullName}
          description={
            lead
              ? `Owner: ${ownerLabel(lead.owner_membership_id)} · Source: ${sourceName}`
              : "Lead profile, ownership workflow, and idempotent conversion."
          }
          actions={
            <>
              <Button asChild variant="outline" size="sm">
                <Link href="/crm/leads">Back to Leads</Link>
              </Button>
              {lead && !isConverted && canClaim && lead.owner_membership_id === null ? (
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  disabled={claimMutation.isPending}
                  onClick={() => void handleClaim()}
                >
                  <UserCheck className="h-4 w-4" aria-hidden="true" />
                  <span>{claimMutation.isPending ? "Claiming..." : "Claim Lead"}</span>
                </Button>
              ) : null}
              {lead && !isConverted && canUpdate ? (
                <Button asChild size="sm">
                  <Link href={`/crm/leads/${lead.id}/edit`}>
                    <Pencil className="h-4 w-4" aria-hidden="true" />
                    <span>Edit Lead</span>
                  </Link>
                </Button>
              ) : null}
            </>
          }
        />

        {statusMessage ? (
          <p className="sr-only" role="status" aria-live="polite">
            {statusMessage}
          </p>
        ) : null}

        {pageError ? <ErrorState title="" message={pageError} /> : null}

        {leadQuery.isLoading ? (
          <div className="grid gap-6 lg:grid-cols-12" aria-busy="true" aria-label="Loading lead record">
            <p className="sr-only">Loading lead record...</p>
            <Card className="lg:col-span-8">
              <CardHeader>
                <Skeleton className="h-5 w-40" />
              </CardHeader>
              <CardContent className="space-y-3">
                <Skeleton className="h-16 w-full" />
                <Skeleton className="h-24 w-full" />
              </CardContent>
            </Card>
            <Card className="lg:col-span-4">
              <CardHeader>
                <Skeleton className="h-5 w-32" />
              </CardHeader>
              <CardContent>
                <Skeleton className="h-20 w-full" />
              </CardContent>
            </Card>
          </div>
        ) : leadQuery.isError || !lead ? (
          <ErrorState
            title=""
            message={parseCrmApiError(leadQuery.error, "Lead not found.").summary}
            onRetry={() => void leadQuery.refetch()}
            retryLabel="Retry"
          />
        ) : (
          <div className="grid gap-6 lg:grid-cols-12">
            <div className="min-w-0 space-y-6 lg:col-span-8">
              <Card aria-label="Lead Summary">
                <CardHeader className="flex-row flex-wrap items-center justify-between gap-3 space-y-0 border-b border-border pb-4">
                  <div className="flex flex-wrap items-center gap-3">
                    <CardTitle>Prospect Information</CardTitle>
                    <CrmStatusBadge status={lead.status} context="Lead" />
                  </div>
                  {isConverted ? (
                    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
                      <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                      Converted (Read-Only)
                    </span>
                  ) : null}
                </CardHeader>
                <CardContent className="space-y-4 pt-5">
                  <dl className="grid gap-4 text-sm sm:grid-cols-2">
                    <div>
                      <dt className="type-supporting">Email</dt>
                      <dd className="mt-0.5 font-medium text-foreground">{lead.email ?? "—"}</dd>
                    </div>
                    <div>
                      <dt className="type-supporting">Phone</dt>
                      <dd className="mt-0.5 font-medium text-foreground">{lead.phone ?? "—"}</dd>
                    </div>
                    <div>
                      <dt className="type-supporting">Company Name</dt>
                      <dd className="mt-0.5 font-medium text-foreground">
                        {lead.company_name ?? "—"}
                      </dd>
                    </div>
                    <div>
                      <dt className="type-supporting">Job Title</dt>
                      <dd className="mt-0.5 font-medium text-foreground">
                        {lead.job_title ?? "—"}
                      </dd>
                    </div>
                    <div>
                      <dt className="type-supporting">Lead Source</dt>
                      <dd className="mt-0.5 font-medium text-foreground">{sourceName}</dd>
                    </div>
                    <div>
                      <dt className="type-supporting">Owner</dt>
                      <dd className="mt-0.5 font-medium text-foreground">
                        {ownerLabel(lead.owner_membership_id)}
                      </dd>
                    </div>
                    <div>
                      <dt className="type-supporting">Estimated Value</dt>
                      <dd className="mt-0.5 font-mono font-medium tabular-nums text-foreground">
                        {lead.estimated_value ? `${lead.currency} ${lead.estimated_value}` : "—"}
                      </dd>
                    </div>
                    <div>
                      <dt className="type-supporting">Updated At</dt>
                      <dd className="mt-0.5 font-medium tabular-nums text-foreground">
                        {new Date(lead.updated_at).toLocaleString()}
                      </dd>
                    </div>
                    {lead.disqualification_reason ? (
                      <div className="sm:col-span-2">
                        <dt className="type-supporting">Disqualification Reason</dt>
                        <dd className="mt-0.5 font-medium text-foreground">
                          {lead.disqualification_reason}
                        </dd>
                      </div>
                    ) : null}
                  </dl>

                  {isConverted ? (
                    <div
                      className="space-y-2 rounded-md border border-border bg-surface-subtle p-4"
                      aria-label="Converted Records"
                    >
                      <p className="text-sm font-medium text-foreground">Converted CRM Records</p>
                      <div className="flex flex-wrap gap-3 text-sm">
                        {lead.converted_account_id ? (
                          <Link
                            href={`/crm/accounts/${lead.converted_account_id}`}
                            className="font-medium text-primary hover:underline"
                          >
                            View Converted Company
                          </Link>
                        ) : null}
                        {resolvedDealId &&
                        (hasPermission("crm:deals:read") || hasPermission("crm:deals:read_all")) ? (
                          <Link
                            className="font-medium text-primary hover:underline"
                            href={`/crm/deals/${resolvedDealId}`}
                          >
                            View Converted Deal
                          </Link>
                        ) : null}
                        {lead.converted_contact_id ? (
                          <Link
                            href={`/crm/contacts/${lead.converted_contact_id}`}
                            className="font-medium text-primary hover:underline"
                          >
                            View Converted Contact
                          </Link>
                        ) : null}
                      </div>
                    </div>
                  ) : null}
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>Tags</CardTitle>
                  <CardDescription>Labels assigned to this prospect.</CardDescription>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="flex flex-wrap gap-2">
                    {(entityTagsQuery.data ?? []).length === 0 ? (
                      <span className="type-supporting">No tags attached.</span>
                    ) : (
                      (entityTagsQuery.data ?? []).map((tag) => (
                        <CrmTagChip
                          key={tag.id}
                          tag={tag}
                          onRemove={
                            canUpdate && !isConverted ? () => void handleDetachTag(tag.id) : undefined
                          }
                          removeDisabled={detachTagMutation.isPending}
                        />
                      ))
                    )}
                  </div>
                  {canUpdate && !isConverted ? (
                    <form
                      onSubmit={handleAttachTag}
                      className="flex flex-wrap items-end gap-2 border-t border-border pt-3"
                    >
                      <div className="w-full space-y-1.5 sm:w-56">
                        <Label htmlFor="attachLeadTag">Attach Tag</Label>
                        <Select
                          id="attachLeadTag"
                          value={selectedTagId}
                          onChange={(e) => setSelectedTagId(e.target.value)}
                        >
                          <option value="">Select tag...</option>
                          {(allTagsQuery.data ?? []).map((tag) => (
                            <option key={tag.id} value={tag.id}>
                              {tag.name}
                            </option>
                          ))}
                        </Select>
                      </div>
                      <Button
                        type="submit"
                        variant="outline"
                        size="sm"
                        disabled={!selectedTagId || attachTagMutation.isPending}
                      >
                        Attach
                      </Button>
                    </form>
                  ) : null}
                </CardContent>
              </Card>
            </div>

            <div className="min-w-0 space-y-6 lg:col-span-4">
              {canAssign && !isConverted ? (
                <Card aria-label="Reassign Owner">
                  <CardHeader>
                    <CardTitle>Assign Owner</CardTitle>
                    <CardDescription>Reassign lead ownership to an active team member.</CardDescription>
                  </CardHeader>
                  <form onSubmit={handleAssign}>
                    <CardContent className="space-y-3">
                      <div className="space-y-1.5">
                        <Label htmlFor="reassignOwnerSelect">Target Member</Label>
                        <Select
                          id="reassignOwnerSelect"
                          value={assignTargetId}
                          onChange={(e) => setAssignTargetId(e.target.value)}
                          required
                        >
                          <option value="">Select active member...</option>
                          {(ownersQuery.data ?? []).map((owner) => (
                            <option key={owner.id} value={owner.id}>
                              {owner.display_name}
                            </option>
                          ))}
                        </Select>
                      </div>
                    </CardContent>
                    <CardFooter>
                      <Button
                        type="submit"
                        variant="secondary"
                        size="sm"
                        disabled={!assignTargetId || reassignMutation.isPending}
                      >
                        {reassignMutation.isPending ? "Assigning..." : "Assign Lead"}
                      </Button>
                    </CardFooter>
                  </form>
                </Card>
              ) : null}

              {canConvert && !isConverted ? (
                <Card aria-label="Convert Lead">
                  <CardHeader>
                    <CardTitle>Conversion</CardTitle>
                    <CardDescription>
                      Creates or links a Company and Contact in a single idempotent transaction.
                    </CardDescription>
                  </CardHeader>
                  <CardContent>
                    {isUnqualified ? (
                      <p className="rounded-md border border-warning-border bg-warning-subtle px-3 py-2 text-xs text-warning-subtle-foreground">
                        Unqualified leads must be re-opened (e.g. to Contacted or Qualified) before
                        conversion.
                      </p>
                    ) : (
                      <Button
                        type="button"
                        className="w-full"
                        onClick={() => {
                          setConvertFeedback(null);
                          setShowConvertModal(true);
                        }}
                      >
                        <ArrowRightLeft className="h-4 w-4" aria-hidden="true" />
                        <span>Convert Lead</span>
                      </Button>
                    )}
                  </CardContent>
                </Card>
              ) : null}

              {!isConverted && canDelete ? (
                <Card aria-label="Danger Zone">
                  <CardHeader>
                    <CardTitle>Danger zone</CardTitle>
                    <CardDescription>Soft-delete this lead from active queues.</CardDescription>
                  </CardHeader>
                  <CardFooter>
                    <Button
                      type="button"
                      variant="danger"
                      size="sm"
                      disabled={deleteMutation.isPending}
                      onClick={() => setConfirmDeleteOpen(true)}
                    >
                      <Trash2 className="h-4 w-4" aria-hidden="true" />
                      <span>Delete</span>
                    </Button>
                  </CardFooter>
                </Card>
              ) : null}
            </div>
          </div>
        )}
        {lead && <RecordTimelinePanel entityType="lead" entityId={lead.id} convertedLead={lead.status === "converted"} />}
      </div>

      {lead ? (
        <Modal
          open={showConvertModal}
          onClose={() => {
            if (!convertMutation.isPending) setShowConvertModal(false);
          }}
          title="Convert Lead"
          description="Create or link a Company and Contact in a single idempotent transaction."
          className="max-w-lg"
        >
          <form onSubmit={handleConvert} className="space-y-4">
            {convertFeedback ? (
              <div
                role="alert"
                aria-live="polite"
                className={
                  convertFeedback.kind === "warning"
                    ? "flex flex-wrap items-center justify-between gap-2 rounded-md border border-warning-border bg-warning-subtle px-3 py-2.5 text-xs text-warning-subtle-foreground"
                    : "flex flex-wrap items-center justify-between gap-2 rounded-md border border-danger-border bg-danger-subtle px-3 py-2.5 text-xs text-danger-subtle-foreground"
                }
              >
                <span>{convertFeedback.text}</span>
                {convertMismatch ? (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={resetIdempotencyKey}
                  >
                    Reset Idempotency Key
                  </Button>
                ) : null}
              </div>
            ) : null}

            {canReadAccounts ? (
              <div className="space-y-1.5">
                <Label htmlFor="convertExistingAccount">Link Existing Company (optional)</Label>
                <Select
                  id="convertExistingAccount"
                  value={existingAccountId}
                  onChange={(e) => setExistingAccountId(e.target.value)}
                >
                  <option value="">
                    {accountsQuery.isLoading ? "Loading companies..." : "Create new company"}
                  </option>
                  {(accountsQuery.data?.items ?? []).map((acc) => (
                    <option key={acc.id} value={acc.id}>
                      {acc.name}
                    </option>
                  ))}
                </Select>
              </div>
            ) : null}

            {!existingAccountId ? (
              <div className="space-y-1.5">
                <Label htmlFor="convertAccountName">Company Name Override (optional)</Label>
                <Input
                  id="convertAccountName"
                  placeholder={lead.company_name ?? "Defaults to lead/contact name"}
                  value={accountNameOverride}
                  onChange={(e) => setAccountNameOverride(e.target.value)}
                />
              </div>
            ) : null}

            <label className="flex items-center gap-2 text-sm text-foreground">
              <input
                type="checkbox"
                checked={contactIsPrimary}
                onChange={(e) => setContactIsPrimary(e.target.checked)}
                className="h-4 w-4 rounded border-border-strong accent-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              />
              <span>Set created contact as primary</span>
            </label>

            {canCreateDeal ? (
              <label className="flex items-center gap-2 text-sm text-foreground">
                <input
                  type="checkbox"
                  checked={createDeal}
                  onChange={(event) => setCreateDeal(event.target.checked)}
                  className="h-4 w-4 rounded border-border-strong accent-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                />
                <span>Also create a deal</span>
              </label>
            ) : null}

            {canCreateDeal && createDeal ? <ConversionDealFields /> : null}

            <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border pt-3">
              <Button
                type="button"
                variant="outline"
                disabled={convertMutation.isPending}
                onClick={() => setShowConvertModal(false)}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={convertMutation.isPending}>
                <ArrowRightLeft className="h-4 w-4" aria-hidden="true" />
                <span>
                  {convertMutation.isPending
                    ? "Converting..."
                    : idempotencyRef.current
                      ? "Retry Conversion"
                      : "Convert Lead"}
                </span>
              </Button>
            </div>
          </form>
        </Modal>
      ) : null}

      <ConfirmDialog
        open={confirmDeleteOpen}
        onClose={() => {
          if (!deleteMutation.isPending) setConfirmDeleteOpen(false);
        }}
        onConfirm={() => void handleDelete()}
        title="Delete lead"
        description={
          lead
            ? `Are you sure you want to delete "${lead.first_name} ${lead.last_name}"?`
            : "Are you sure you want to delete this lead?"
        }
        confirmLabel="Delete"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </CrmRouteGuard>
  );
}
