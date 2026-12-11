"use client";

import { ArrowRightLeft, Lock, Pencil, Trash2, UserCheck } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { CrmStatusBadge, CrmTagChip } from "@/components/crm/status-badge";
import { PageHeader } from "@/components/layout/page-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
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
import { ApiClientError } from "@/services/api-client";
import { parseCrmApiError } from "@/services/crm";
import type { LeadConvertPayload } from "@/types/crm";
import { DealValueFields, PipelineFields } from "@/components/crm/deal-fields";
import { DealFeedback } from "@/components/crm/deal-feedback";
import { usePipelines } from "@/hooks/use-deals";

function ConversionDealFields() {
  const pipelines = usePipelines(true);
  return <fieldset className="crm-panel space-y-3">
    <legend>Deal details</legend>
    <DealFeedback error={pipelines.error} />
    <PipelineFields pipelines={pipelines.data ?? []} required={false} />
    <DealValueFields optionalTitle />
  </fieldset>;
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
  const canManageTags = hasPermission("crm:tags:manage");
  const canReadAccounts = hasPermission("crm:accounts:read");

  const leadQuery = useLead(leadId, Boolean(leadId && canRead));
  const sourcesQuery = useLeadSources(true, canRead);
  const entityTagsQuery = useEntityTags("lead", leadId, Boolean(leadId && canRead));
  const allTagsQuery = useCrmTags(canRead && canManageTags);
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
  const canCreateDeal = hasPermission("crm:deals:create");

  const [feedback, setFeedback] = useState<{
    kind: "success" | "warning" | "error";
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
      ...(createDeal && canCreateDeal ? {
        create_deal: true,
        deal: {
          title: field("title"), pipeline_id: field("pipeline_id"), stage_id: field("stage_id"),
          amount: field("amount"), currency: field("currency"),
          expected_close_date: field("expected_close_date"),
        },
      } : {}),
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
    setFeedback(null);
  }

  async function handleClaim() {
    if (!lead) return;
    setFeedback(null);
    try {
      await claimMutation.mutateAsync(lead.id);
      setFeedback({ kind: "success", text: "Lead claimed and assigned to you." });
    } catch (error) {
      setFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Unable to claim lead.").summary,
      });
    }
  }

  async function handleAssign(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!lead || !assignTargetId) return;
    setFeedback(null);
    try {
      await reassignMutation.mutateAsync({
        entity_type: "lead",
        entity_ids: [lead.id],
        target_owner_membership_id: assignTargetId,
      });
      setAssignTargetId("");
      setFeedback({ kind: "success", text: "Lead owner updated." });
    } catch (error) {
      setFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Unable to reassign lead.").summary,
      });
    }
  }

  async function handleAttachTag(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!lead || !selectedTagId) return;
    setFeedback(null);
    try {
      await attachTagMutation.mutateAsync({
        entity_type: "lead",
        entity_id: lead.id,
        tag_id: selectedTagId,
      });
      setSelectedTagId("");
      setFeedback({ kind: "success", text: "Tag attached to lead." });
    } catch (error) {
      setFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Unable to attach tag.").summary,
      });
    }
  }

  async function handleDetachTag(tagId: string) {
    if (!lead) return;
    setFeedback(null);
    try {
      await detachTagMutation.mutateAsync({
        entity_type: "lead",
        entity_id: lead.id,
        tag_id: tagId,
      });
      setFeedback({ kind: "success", text: "Tag removed from lead." });
    } catch (error) {
      setFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Unable to remove tag.").summary,
      });
    }
  }

  async function handleDelete() {
    if (!lead) return;
    setFeedback(null);
    try {
      await deleteMutation.mutateAsync(lead.id);
      router.push("/crm/leads");
    } catch (error) {
      setFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Unable to delete lead.").summary,
      });
    }
  }

  async function handleConvert(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!lead) return;
    setFeedback(null);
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
      setFeedback({
        kind: "success",
        text: `Lead converted cleanly. Linked company "${response.account.name}" and contact "${response.contact.first_name} ${response.contact.last_name}".`,
      });
    } catch (error) {
      if (error instanceof ApiClientError && error.status === 409) {
        setFeedback({
          kind: "warning",
          text: error.message,
        });
        return;
      }
      if (error instanceof ApiClientError && error.status === 422) {
        setConvertMismatch(true);
        setFeedback({
          kind: "error",
          text: error.message,
        });
        return;
      }
      setFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Lead conversion failed.").summary,
      });
    }
  }

  return (
    <CrmRouteGuard permission="crm:leads:read" title="Lead Details">
      <div className="space-y-6">
        <PageHeader
          title={lead ? `${lead.first_name} ${lead.last_name}` : "Lead Details"}
          description="Lead profile, ownership workflow, and idempotent conversion."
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
              {lead && !isConverted && canDelete ? (
                <Button
                  type="button"
                  variant="destructive"
                  size="sm"
                  disabled={deleteMutation.isPending}
                  onClick={() => void handleDelete()}
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                  <span>Delete</span>
                </Button>
              ) : null}
            </>
          }
        />

        {feedback ? (
          <div
            role="alert"
            aria-live="polite"
            className={
              feedback.kind === "error"
                ? "crm-alert-danger flex flex-wrap items-center justify-between gap-3 text-sm"
                : feedback.kind === "warning"
                  ? "crm-alert-warning flex flex-wrap items-center justify-between gap-3 text-sm"
                  : "crm-alert-success text-sm"
            }
          >
            <span>{feedback.text}</span>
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

        {leadQuery.isLoading ? (
          <div className="crm-surface space-y-3" aria-busy="true">
            <p className="text-sm text-muted-foreground">Loading lead record...</p>
            <div className="h-12 animate-pulse rounded bg-muted" />
          </div>
        ) : leadQuery.isError || !lead ? (
          <div className="crm-alert-danger text-sm" role="alert">
            {parseCrmApiError(leadQuery.error, "Lead not found.").summary}
          </div>
        ) : (
          <div className="grid gap-6 lg:grid-cols-3">
            <section className="crm-surface space-y-4 lg:col-span-2" aria-label="Lead Summary">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b pb-3">
                <div className="flex items-center gap-3">
                  <h2 className="text-base font-semibold">Prospect Information</h2>
                  <CrmStatusBadge status={lead.status} context="Lead" />
                </div>
                {isConverted ? (
                  <span className="inline-flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
                    <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                    Converted (Read-Only)
                  </span>
                ) : null}
              </div>

              <dl className="grid gap-4 text-sm sm:grid-cols-2">
                <div>
                  <dt className="text-xs text-muted-foreground">Email</dt>
                  <dd className="font-medium">{lead.email ?? "—"}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">Phone</dt>
                  <dd className="font-medium">{lead.phone ?? "—"}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">Company Name</dt>
                  <dd className="font-medium">{lead.company_name ?? "—"}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">Job Title</dt>
                  <dd className="font-medium">{lead.job_title ?? "—"}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">Lead Source</dt>
                  <dd className="font-medium">{sourceName}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">Owner</dt>
                  <dd className="font-medium">{ownerLabel(lead.owner_membership_id)}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">Estimated Value</dt>
                  <dd className="font-mono font-medium">
                    {lead.estimated_value ? `${lead.currency} ${lead.estimated_value}` : "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">Updated At</dt>
                  <dd className="font-medium">{new Date(lead.updated_at).toLocaleString()}</dd>
                </div>
                {lead.disqualification_reason ? (
                  <div className="sm:col-span-2">
                    <dt className="text-xs text-muted-foreground">
                      Disqualification Reason
                    </dt>
                    <dd className="font-medium">{lead.disqualification_reason}</dd>
                  </div>
                ) : null}
              </dl>

              {isConverted ? (
                <div className="crm-panel space-y-2" aria-label="Converted Records">
                  <p className="text-sm font-medium">Converted CRM Records</p>
                  <div className="flex flex-wrap gap-3 text-sm">
                    {lead.converted_account_id ? (
                      <Link
                        href={`/crm/accounts/${lead.converted_account_id}`}
                        className="font-medium text-primary underline"
                      >
                        View Converted Company
                      </Link>
                    ) : null}
                    {(lead.converted_deal_id ?? convertedDealId) &&
                      (hasPermission("crm:deals:read") || hasPermission("crm:deals:read_all")) &&
                      <Link className="underline" href={`/crm/deals/${lead.converted_deal_id ?? convertedDealId}`}>
                        View Converted Deal
                      </Link>}
                    {lead.converted_contact_id ? (
                      <Link
                        href={`/crm/contacts/${lead.converted_contact_id}`}
                        className="font-medium text-primary underline"
                      >
                        View Converted Contact
                      </Link>
                    ) : null}
                  </div>
                </div>
              ) : null}

              <div className="space-y-3 border-t pt-4">
                <h3 className="text-sm font-semibold">Tags</h3>
                <div className="flex flex-wrap gap-2">
                  {(entityTagsQuery.data ?? []).length === 0 ? (
                    <span className="text-xs text-muted-foreground">No tags attached.</span>
                  ) : (
                    (entityTagsQuery.data ?? []).map((tag) => (
                      <CrmTagChip
                        key={tag.id}
                        tag={tag}
                        onRemove={
                          canUpdate && !isConverted
                            ? () => void handleDetachTag(tag.id)
                            : undefined
                        }
                        removeDisabled={detachTagMutation.isPending}
                      />
                    ))
                  )}
                </div>
                {canManageTags && !isConverted ? (
                  <form onSubmit={handleAttachTag} className="flex flex-wrap items-end gap-2">
                    <div className="space-y-1">
                      <Label htmlFor="attachLeadTag" className="text-xs">
                        Attach Tag
                      </Label>
                      <select
                        id="attachLeadTag"
                        value={selectedTagId}
                        onChange={(e) => setSelectedTagId(e.target.value)}
                        className="crm-focus-ring flex h-9 rounded-md border border-input bg-background px-2 text-sm"
                      >
                        <option value="">Select tag...</option>
                        {(allTagsQuery.data ?? []).map((tag) => (
                          <option key={tag.id} value={tag.id}>
                            {tag.name}
                          </option>
                        ))}
                      </select>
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
              </div>
            </section>

            <div className="space-y-6">
              {canAssign && !isConverted ? (
                <section className="crm-surface space-y-3" aria-label="Reassign Owner">
                  <h2 className="text-base font-semibold">Assign Owner</h2>
                  <form onSubmit={handleAssign} className="space-y-3">
                    <div className="space-y-1.5">
                      <Label htmlFor="reassignOwnerSelect">Target Member</Label>
                      <select
                        id="reassignOwnerSelect"
                        value={assignTargetId}
                        onChange={(e) => setAssignTargetId(e.target.value)}
                        className="crm-focus-ring flex h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                        required
                      >
                        <option value="">Select active member...</option>
                        {(ownersQuery.data ?? []).map((owner) => (
                          <option key={owner.id} value={owner.id}>
                            {owner.display_name}
                          </option>
                        ))}
                      </select>
                    </div>
                    <Button
                      type="submit"
                      variant="secondary"
                      size="sm"
                      disabled={!assignTargetId || reassignMutation.isPending}
                    >
                      {reassignMutation.isPending ? "Assigning..." : "Assign Lead"}
                    </Button>
                  </form>
                </section>
              ) : null}

              {canConvert && !isConverted ? (
                <section className="crm-surface space-y-4" aria-label="Convert Lead">
                  <div className="space-y-1">
                    <h2 className="text-base font-semibold">Convert Lead</h2>
                    <p className="text-xs text-muted-foreground">
                      Creates or links a Company and Contact in a single idempotent
                      transaction.
                    </p>
                  </div>

                  {isUnqualified ? (
                    <p className="crm-alert-warning text-xs">
                      Unqualified leads must be re-opened (e.g. to Contacted or Qualified)
                      before conversion.
                    </p>
                  ) : (
                    <form onSubmit={handleConvert} className="space-y-3">
                      {canReadAccounts && accountsQuery.data ? (
                        <div className="space-y-1.5">
                          <Label htmlFor="convertExistingAccount">
                            Link Existing Company (optional)
                          </Label>
                          <select
                            id="convertExistingAccount"
                            value={existingAccountId}
                            onChange={(e) => setExistingAccountId(e.target.value)}
                            className="crm-focus-ring flex h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                          >
                            <option value="">Create new company</option>
                            {accountsQuery.data.items.map((acc) => (
                              <option key={acc.id} value={acc.id}>
                                {acc.name}
                              </option>
                            ))}
                          </select>
                        </div>
                      ) : null}

                      {!existingAccountId ? (
                        <div className="space-y-1.5">
                          <Label htmlFor="convertAccountName">
                            Company Name Override (optional)
                          </Label>
                          <Input
                            id="convertAccountName"
                            placeholder={lead.company_name ?? "Defaults to lead/contact name"}
                            value={accountNameOverride}
                            onChange={(e) => setAccountNameOverride(e.target.value)}
                          />
                        </div>
                      ) : null}

                      <label className="flex items-center gap-2 text-sm">
                        <input
                          type="checkbox"
                          checked={contactIsPrimary}
                          onChange={(e) => setContactIsPrimary(e.target.checked)}
                        />
                        <span>Set created contact as primary</span>
                      </label>

                      {canCreateDeal && <label className="flex items-center gap-2 text-sm">
                        <input type="checkbox" checked={createDeal} onChange={(event) => setCreateDeal(event.target.checked)} />
                        Also create a deal
                      </label>}
                      {canCreateDeal && createDeal && <ConversionDealFields />}
                      <Button
                        type="submit"
                        className="w-full"
                        disabled={convertMutation.isPending}
                      >
                        <ArrowRightLeft className="h-4 w-4" aria-hidden="true" />
                        <span>
                          {convertMutation.isPending
                            ? "Converting..."
                            : idempotencyRef.current
                              ? "Retry Conversion"
                              : "Convert Lead"}
                        </span>
                      </Button>
                    </form>
                  )}
                </section>
              ) : null}
            </div>
          </div>
        )}
      </div>
    </CrmRouteGuard>
  );
}
