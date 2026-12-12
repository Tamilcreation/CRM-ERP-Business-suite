"use client";

import { AlertTriangle } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { useAuth } from "@/hooks/use-auth";
import {
  useBulkReassignOwnership,
  useCreateLead,
  useCrmOwners,
  useLeadSources,
  useUpdateLead,
} from "@/hooks/use-crm";
import { ApiClientError } from "@/services/api-client";
import { parseCrmApiError } from "@/services/crm";
import { toast } from "@/stores/toast-store";
import type { CrmLead, DuplicateWarning, LeadCreatePayload, LeadStatus } from "@/types/crm";

const EDITABLE_STATUS_OPTIONS: readonly LeadStatus[] = [
  "new",
  "contacted",
  "qualified",
  "unqualified",
];

function getAllowedNextStatuses(current: string): LeadStatus[] {
  switch (current) {
    case "new":
      return ["new", "contacted", "qualified", "unqualified"];
    case "contacted":
      return ["contacted", "qualified", "unqualified"];
    case "qualified":
      return ["qualified", "unqualified"];
    case "unqualified":
      return ["unqualified", "contacted", "qualified"];
    default:
      return [...EDITABLE_STATUS_OPTIONS];
  }
}

export function LeadForm({
  mode,
  initialLead,
}: {
  mode: "create" | "edit";
  initialLead?: CrmLead;
}) {
  const router = useRouter();
  const { hasPermission } = useAuth();

  const canReadLead = hasPermission("crm:leads:read");
  const canAssignLead = hasPermission("crm:leads:assign");
  const sourcesQuery = useLeadSources(mode === "edit", true);
  const ownersQuery = useCrmOwners(canAssignLead);

  const createMutation = useCreateLead();
  const updateMutation = useUpdateLead(initialLead?.id ?? "");
  const reassignMutation = useBulkReassignOwnership();

  const [firstName, setFirstName] = useState(initialLead?.first_name ?? "");
  const [lastName, setLastName] = useState(initialLead?.last_name ?? "");
  const [email, setEmail] = useState(initialLead?.email ?? "");
  const [phone, setPhone] = useState(initialLead?.phone ?? "");
  const [companyName, setCompanyName] = useState(initialLead?.company_name ?? "");
  const [jobTitle, setJobTitle] = useState(initialLead?.job_title ?? "");
  const [sourceId, setSourceId] = useState(initialLead?.source_id ?? "");
  const [ownerMembershipId, setOwnerMembershipId] = useState(
    initialLead?.owner_membership_id ?? ""
  );
  const [estimatedValue, setEstimatedValue] = useState(initialLead?.estimated_value ?? "");
  const [currency, setCurrency] = useState(initialLead?.currency ?? "");
  const [status, setStatus] = useState<LeadStatus>((initialLead?.status as LeadStatus) ?? "new");
  const [disqualificationReason, setDisqualificationReason] = useState(
    initialLead?.disqualification_reason ?? ""
  );

  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [duplicateConflict, setDuplicateConflict] = useState(false);
  const [createdWarnings, setCreatedWarnings] = useState<{
    leadId: string;
    warnings: DuplicateWarning[];
  } | null>(null);

  const isConverted = mode === "edit" && initialLead?.status === "converted";
  const isSubmitting =
    createMutation.isPending || updateMutation.isPending || reassignMutation.isPending;

  function buildCreatePayload(allowDuplicate: boolean): LeadCreatePayload {
    return {
      first_name: firstName.trim(),
      last_name: lastName.trim(),
      email: email.trim() || null,
      phone: phone.trim() || null,
      company_name: companyName.trim() || null,
      job_title: jobTitle.trim() || null,
      source_id: sourceId || null,
      owner_membership_id: canAssignLead && ownerMembershipId ? ownerMembershipId : null,
      estimated_value: estimatedValue.trim() || null,
      currency: currency.trim() ? currency.trim().toUpperCase() : null,
      allow_duplicate: allowDuplicate,
    };
  }

  async function submitCreate(allowDuplicate: boolean) {
    setErrorMessage(null);
    setFieldErrors({});
    setDuplicateConflict(false);
    try {
      const created = await createMutation.mutateAsync(buildCreatePayload(allowDuplicate));
      if (created.duplicate_warnings && created.duplicate_warnings.length > 0) {
        setCreatedWarnings({
          leadId: created.id,
          warnings: created.duplicate_warnings,
        });
        toast({ title: "Lead created with duplicate warnings.", variant: "warning" });
        return;
      }
      toast({ title: "Lead created.", variant: "success" });
      if (canReadLead) router.push(`/crm/leads/${created.id}`);
    } catch (error) {
      if (error instanceof ApiClientError && error.status === 409) {
        setDuplicateConflict(true);
        setErrorMessage(error.message);
        return;
      }
      const parsed = parseCrmApiError(error, "Unable to save lead.");
      setErrorMessage(parsed.summary);
      setFieldErrors(parsed.fieldErrors);
    }
  }

  async function submitEdit() {
    if (!initialLead) return;
    setErrorMessage(null);
    setFieldErrors({});
    try {
      await updateMutation.mutateAsync({
        first_name: firstName.trim(),
        last_name: lastName.trim(),
        email: email.trim() || null,
        phone: phone.trim() || null,
        company_name: companyName.trim() || null,
        job_title: jobTitle.trim() || null,
        source_id: sourceId || null,
        status,
        estimated_value: estimatedValue.trim() || null,
        currency: currency.trim() ? currency.trim().toUpperCase() : undefined,
        disqualification_reason:
          status === "unqualified" ? disqualificationReason.trim() || null : undefined,
      });

      if (
        canAssignLead &&
        ownerMembershipId &&
        ownerMembershipId !== (initialLead.owner_membership_id ?? "")
      ) {
        await reassignMutation.mutateAsync({
          entity_type: "lead",
          entity_ids: [initialLead.id],
          target_owner_membership_id: ownerMembershipId,
        });
      }

      toast({ title: "Lead updated.", variant: "success" });
      router.push(`/crm/leads/${initialLead.id}`);
    } catch (error) {
      const parsed = parseCrmApiError(error, "Unable to update lead.");
      setErrorMessage(parsed.summary);
      setFieldErrors(parsed.fieldErrors);
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (mode === "create") {
      void submitCreate(false);
    } else {
      void submitEdit();
    }
  }

  if (mode === "create" && createMutation.isSuccess && !canReadLead && !createdWarnings) {
    return (
      <Card className="max-w-lg">
        <CardContent className="pt-5">
          <p className="type-body font-medium text-foreground" role="status">
            Lead created.
          </p>
        </CardContent>
      </Card>
    );
  }

  if (createdWarnings) {
    return (
      <Card aria-live="polite">
        <CardHeader>
          <CardTitle>Lead saved with notices</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div
            className="space-y-2 rounded-md border border-warning-border bg-warning-subtle px-4 py-3 text-warning-subtle-foreground"
            role="status"
          >
            <div className="flex items-center gap-2 font-medium">
              <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>Lead created with potential duplicate warnings</span>
            </div>
            <p className="text-sm">
              Possible matching records were found in your visible scope:
            </p>
            <ul className="list-disc space-y-1 pl-5 text-sm">
              {createdWarnings.warnings.map((w) => (
                <li key={`${w.entity_type}-${w.entity_id}-${w.match_field}`}>
                  Matched <span className="font-medium">{w.match_field}</span> on{" "}
                  {w.entity_type}: <span className="font-medium">{w.display_name}</span>
                </li>
              ))}
            </ul>
          </div>
        </CardContent>
        <CardFooter>
          <Button asChild size="sm">
            <Link href={`/crm/leads/${createdWarnings.leadId}`}>Open Created Lead</Link>
          </Button>
          <Button asChild variant="outline" size="sm">
            <Link href="/crm/leads">Back to Leads</Link>
          </Button>
        </CardFooter>
      </Card>
    );
  }

  const allowedStatuses = initialLead
    ? getAllowedNextStatuses(initialLead.status)
    : [...EDITABLE_STATUS_OPTIONS];

  return (
    <form onSubmit={handleSubmit} className="space-y-6" noValidate>
      {isConverted ? (
        <div
          className="rounded-md border border-warning-border bg-warning-subtle px-4 py-3 text-sm text-warning-subtle-foreground"
          role="alert"
        >
          Converted leads are immutable and cannot be edited. Return to the lead detail page to
          view linked records.
        </div>
      ) : null}

      {errorMessage ? (
        <ErrorState
          title=""
          message={errorMessage}
          action={
            duplicateConflict && mode === "create" ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={isSubmitting}
                onClick={() => void submitCreate(true)}
              >
                Create anyway
              </Button>
            ) : undefined
          }
        />
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle>Contact & company details</CardTitle>
          <CardDescription>Prospect identity, work email, and organization.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="leadFirstName">First Name *</Label>
            <Input
              id="leadFirstName"
              value={firstName}
              disabled={isConverted}
              aria-invalid={Boolean(fieldErrors.first_name)}
              onChange={(e) => setFirstName(e.target.value)}
              required
            />
            {fieldErrors.first_name ? (
              <p className="text-xs text-destructive" role="alert">
                {fieldErrors.first_name}
              </p>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="leadLastName">Last Name *</Label>
            <Input
              id="leadLastName"
              value={lastName}
              disabled={isConverted}
              aria-invalid={Boolean(fieldErrors.last_name)}
              onChange={(e) => setLastName(e.target.value)}
              required
            />
            {fieldErrors.last_name ? (
              <p className="text-xs text-destructive" role="alert">
                {fieldErrors.last_name}
              </p>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="leadEmail">Email</Label>
            <Input
              id="leadEmail"
              type="email"
              value={email}
              disabled={isConverted}
              aria-invalid={Boolean(fieldErrors.email)}
              onChange={(e) => setEmail(e.target.value)}
            />
            {fieldErrors.email ? (
              <p className="text-xs text-destructive" role="alert">
                {fieldErrors.email}
              </p>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="leadPhone">Phone</Label>
            <Input
              id="leadPhone"
              value={phone}
              disabled={isConverted}
              aria-invalid={Boolean(fieldErrors.phone)}
              onChange={(e) => setPhone(e.target.value)}
            />
            {fieldErrors.phone ? (
              <p className="text-xs text-destructive" role="alert">
                {fieldErrors.phone}
              </p>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="leadCompany">Company Name</Label>
            <Input
              id="leadCompany"
              value={companyName}
              disabled={isConverted}
              aria-invalid={Boolean(fieldErrors.company_name)}
              onChange={(e) => setCompanyName(e.target.value)}
            />
            {fieldErrors.company_name ? (
              <p className="text-xs text-destructive" role="alert">
                {fieldErrors.company_name}
              </p>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="leadJobTitle">Job Title</Label>
            <Input
              id="leadJobTitle"
              value={jobTitle}
              disabled={isConverted}
              aria-invalid={Boolean(fieldErrors.job_title)}
              onChange={(e) => setJobTitle(e.target.value)}
            />
            {fieldErrors.job_title ? (
              <p className="text-xs text-destructive" role="alert">
                {fieldErrors.job_title}
              </p>
            ) : null}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Qualification & ownership</CardTitle>
          <CardDescription>Attribution, estimated value, and lifecycle status.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="leadSource">Lead Source</Label>
            <Select
              id="leadSource"
              value={sourceId}
              disabled={isConverted}
              aria-invalid={Boolean(fieldErrors.source_id)}
              onChange={(e) => setSourceId(e.target.value)}
            >
              <option value="">None</option>
              {(sourcesQuery.data ?? []).map((src) => (
                <option key={src.id} value={src.id}>
                  {src.name}
                  {src.is_active ? "" : " (inactive)"}
                </option>
              ))}
            </Select>
            {fieldErrors.source_id ? (
              <p className="text-xs text-destructive" role="alert">
                {fieldErrors.source_id}
              </p>
            ) : null}
          </div>

          {canAssignLead ? (
            <div className="space-y-1.5">
              <Label htmlFor="leadOwner">Assign Owner</Label>
              <Select
                id="leadOwner"
                value={ownerMembershipId}
                disabled={isConverted}
                aria-invalid={Boolean(fieldErrors.owner_membership_id)}
                onChange={(e) => setOwnerMembershipId(e.target.value)}
              >
                <option value="">
                  {mode === "create" ? "Leave unassigned" : "Keep current owner"}
                </option>
                {(ownersQuery.data ?? []).map((owner) => (
                  <option key={owner.id} value={owner.id}>
                    {owner.display_name}
                  </option>
                ))}
              </Select>
              {fieldErrors.owner_membership_id ? (
                <p className="text-xs text-destructive" role="alert">
                  {fieldErrors.owner_membership_id}
                </p>
              ) : null}
            </div>
          ) : null}

          <div className="space-y-1.5">
            <Label htmlFor="leadEstimatedValue">Estimated Value</Label>
            <Input
              id="leadEstimatedValue"
              type="number"
              min="0"
              step="0.01"
              value={estimatedValue}
              disabled={isConverted}
              aria-invalid={Boolean(fieldErrors.estimated_value)}
              onChange={(e) => setEstimatedValue(e.target.value)}
              className="tabular-nums"
            />
            {fieldErrors.estimated_value ? (
              <p className="text-xs text-destructive" role="alert">
                {fieldErrors.estimated_value}
              </p>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="leadCurrency">Currency (ISO 4217)</Label>
            <Input
              id="leadCurrency"
              maxLength={3}
              placeholder="Org default (e.g. USD)"
              value={currency}
              disabled={isConverted}
              aria-invalid={Boolean(fieldErrors.currency)}
              onChange={(e) => setCurrency(e.target.value.toUpperCase())}
            />
            {fieldErrors.currency ? (
              <p className="text-xs text-destructive" role="alert">
                {fieldErrors.currency}
              </p>
            ) : null}
          </div>

          {mode === "edit" && !isConverted ? (
            <>
              <div className="space-y-1.5">
                <Label htmlFor="leadStatus">Status</Label>
                <Select
                  id="leadStatus"
                  value={status}
                  onChange={(e) => setStatus(e.target.value as LeadStatus)}
                >
                  {allowedStatuses.map((option) => (
                    <option key={option} value={option}>
                      {option}
                    </option>
                  ))}
                </Select>
              </div>

              {status === "unqualified" ? (
                <div className="space-y-1.5">
                  <Label htmlFor="leadDisqReason">Disqualification Reason</Label>
                  <Input
                    id="leadDisqReason"
                    value={disqualificationReason}
                    onChange={(e) => setDisqualificationReason(e.target.value)}
                  />
                </div>
              ) : null}
            </>
          ) : null}
        </CardContent>
        <CardFooter className="justify-end">
          <Button asChild type="button" variant="outline">
            <Link href={initialLead ? `/crm/leads/${initialLead.id}` : "/crm/leads"}>Cancel</Link>
          </Button>
          {!isConverted ? (
            <Button type="submit" disabled={isSubmitting}>
              {isSubmitting
                ? "Saving..."
                : mode === "create"
                  ? "Create Lead"
                  : "Save Changes"}
            </Button>
          ) : null}
        </CardFooter>
      </Card>
    </form>
  );
}
