"use client";

import { Pencil, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { CrmStatusBadge, CrmTagChip } from "@/components/crm/status-badge";
import { PageHeader } from "@/components/layout/page-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/hooks/use-auth";
import {
  useAccount,
  useContacts,
  useDeleteAccount,
  useDetachTag,
  useEntityTags,
  useUpdateAccount,
} from "@/hooks/use-crm";
import { parseCrmApiError } from "@/services/crm";
import type { AccountStatus } from "@/types/crm";

export default function CrmAccountDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const accountId = typeof params?.id === "string" ? params.id : "";

  const { hasPermission } = useAuth();
  const canRead = hasPermission("crm:accounts:read");
  const canUpdate = hasPermission("crm:accounts:update");
  const canDelete = hasPermission("crm:accounts:delete");
  const canReadContacts = hasPermission("crm:contacts:read");
  const canReadTags =
    canRead || hasPermission("crm:leads:read") || hasPermission("crm:tags:manage");

  const accountQuery = useAccount(accountId, Boolean(accountId && canRead));
  const contactsQuery = useContacts(
    { account_id: accountId, limit: 50, offset: 0 },
    Boolean(accountId && canRead && canReadContacts)
  );
  const tagsQuery = useEntityTags("account", accountId, Boolean(accountId && canRead && canReadTags));

  const updateMutation = useUpdateAccount(accountId);
  const deleteMutation = useDeleteAccount();
  const detachTagMutation = useDetachTag();

  const [editing, setEditing] = useState(false);
  const [name, setName] = useState("");
  const [industry, setIndustry] = useState("");
  const [website, setWebsite] = useState("");
  const [phone, setPhone] = useState("");
  const [annualRevenue, setAnnualRevenue] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [status, setStatus] = useState<AccountStatus>("active");

  const [feedback, setFeedback] = useState<{
    kind: "success" | "error";
    text: string;
  } | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    const acc = accountQuery.data;
    if (!acc) return;
    setName(acc.name);
    setIndustry(acc.industry ?? "");
    setWebsite(acc.website ?? "");
    setPhone(acc.phone ?? "");
    setAnnualRevenue(acc.annual_revenue ?? "");
    setCurrency(acc.currency);
    setStatus((acc.status as AccountStatus) || "active");
  }, [accountQuery.data]);

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFeedback(null);
    setFieldErrors({});
    try {
      await updateMutation.mutateAsync({
        name: name.trim(),
        industry: industry.trim() || null,
        website: website.trim() || null,
        phone: phone.trim() || null,
        annual_revenue: annualRevenue.trim() || null,
        currency: currency.trim().toUpperCase(),
        status,
      });
      setEditing(false);
      setFeedback({ kind: "success", text: "Company updated." });
    } catch (error) {
      const parsed = parseCrmApiError(error, "Unable to update company.");
      setFeedback({ kind: "error", text: parsed.summary });
      setFieldErrors(parsed.fieldErrors);
    }
  }

  async function handleDelete() {
    if (!accountId) return;
    setFeedback(null);
    try {
      await deleteMutation.mutateAsync(accountId);
      router.push("/crm/accounts");
    } catch (error) {
      setFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Unable to delete company.").summary,
      });
    }
  }

  async function handleDetachTag(tagId: string) {
    if (!accountId) return;
    setFeedback(null);
    try {
      await detachTagMutation.mutateAsync({
        entity_type: "account",
        entity_id: accountId,
        tag_id: tagId,
      });
      setFeedback({ kind: "success", text: "Tag removed from company." });
    } catch (error) {
      setFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Unable to remove tag.").summary,
      });
    }
  }

  const account = accountQuery.data;

  return (
    <CrmRouteGuard permission="crm:accounts:read" title="Company Details">
      <div className="space-y-6">
        <PageHeader
          title={account ? account.name : "Company Details"}
          description="Account profile, active contacts, and soft-delete dependency checks."
          actions={
            <>
              <Button asChild variant="outline" size="sm">
                <Link href="/crm/accounts">Back to Companies</Link>
              </Button>
              {account && canUpdate ? (
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  onClick={() => setEditing((prev) => !prev)}
                >
                  <Pencil className="h-4 w-4" aria-hidden="true" />
                  <span>{editing ? "Cancel Edit" : "Edit Company"}</span>
                </Button>
              ) : null}
              {account && canDelete ? (
                <Button
                  type="button"
                  variant="destructive"
                  size="sm"
                  disabled={deleteMutation.isPending}
                  onClick={() => void handleDelete()}
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                  <span>Delete Company</span>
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
                ? "crm-alert-danger text-sm"
                : "crm-alert-success text-sm"
            }
          >
            {feedback.text}
          </div>
        ) : null}

        {accountQuery.isLoading ? (
          <div className="crm-surface text-sm text-muted-foreground" aria-busy="true">
            Loading company details...
          </div>
        ) : accountQuery.isError || !account ? (
          <div className="crm-alert-danger text-sm" role="alert">
            {parseCrmApiError(accountQuery.error, "Company not found.").summary}
          </div>
        ) : editing ? (
          <form onSubmit={handleSave} className="crm-surface space-y-4" noValidate>
            <h2 className="text-base font-semibold">Edit Company</h2>
            <div className="grid gap-4 md:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="editAccName">Company Name *</Label>
                <Input
                  id="editAccName"
                  value={name}
                  aria-invalid={Boolean(fieldErrors.name)}
                  onChange={(e) => setName(e.target.value)}
                  required
                />
                {fieldErrors.name ? (
                  <p className="text-xs text-destructive" role="alert">
                    {fieldErrors.name}
                  </p>
                ) : null}
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="editAccStatus">Status</Label>
                <select
                  id="editAccStatus"
                  value={status}
                  onChange={(e) => setStatus(e.target.value as AccountStatus)}
                  className="crm-focus-ring flex h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                >
                  <option value="active">active</option>
                  <option value="inactive">inactive</option>
                </select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="editAccIndustry">Industry</Label>
                <Input
                  id="editAccIndustry"
                  value={industry}
                  onChange={(e) => setIndustry(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="editAccWebsite">Website</Label>
                <Input
                  id="editAccWebsite"
                  value={website}
                  onChange={(e) => setWebsite(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="editAccPhone">Phone</Label>
                <Input
                  id="editAccPhone"
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="editAccCurrency">Currency</Label>
                <Input
                  id="editAccCurrency"
                  maxLength={3}
                  value={currency}
                  onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                />
              </div>
            </div>
            <div className="flex gap-2">
              <Button type="submit" size="sm" disabled={updateMutation.isPending}>
                {updateMutation.isPending ? "Saving..." : "Save Changes"}
              </Button>
            </div>
          </form>
        ) : (
          <div className="grid gap-6 lg:grid-cols-2">
            <section className="crm-surface space-y-4">
              <div className="flex items-center justify-between border-b pb-3">
                <h2 className="text-base font-semibold">Company Profile</h2>
                <CrmStatusBadge status={account.status} context="Company" />
              </div>
              <dl className="grid gap-3 text-sm sm:grid-cols-2">
                <div>
                  <dt className="text-xs text-muted-foreground">Industry</dt>
                  <dd className="font-medium">{account.industry ?? "—"}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">Website</dt>
                  <dd className="font-medium">{account.website ?? "—"}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">Phone</dt>
                  <dd className="font-medium">{account.phone ?? "—"}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">Annual Revenue</dt>
                  <dd className="font-mono font-medium">
                    {account.annual_revenue
                      ? `${account.currency} ${account.annual_revenue}`
                      : account.currency}
                  </dd>
                </div>
              </dl>

              {canReadTags ? (
                <div className="space-y-2 border-t pt-3">
                  <h3 className="text-xs font-semibold uppercase text-muted-foreground">
                    Tags
                  </h3>
                  <div className="flex flex-wrap gap-2">
                    {(tagsQuery.data ?? []).length === 0 ? (
                      <span className="text-xs text-muted-foreground">No tags</span>
                    ) : (
                      (tagsQuery.data ?? []).map((tag) => (
                        <CrmTagChip
                          key={tag.id}
                          tag={tag}
                          onRemove={
                            canUpdate ? () => void handleDetachTag(tag.id) : undefined
                          }
                          removeDisabled={detachTagMutation.isPending}
                        />
                      ))
                    )}
                  </div>
                </div>
              ) : null}
            </section>

            {canReadContacts ? (
              <section className="crm-surface space-y-3" aria-label="Linked Contacts">
                <h2 className="text-base font-semibold">Linked Contacts</h2>
                {(contactsQuery.data?.items ?? []).length === 0 ? (
                  <p className="text-sm text-muted-foreground">
                    No contacts are linked to this company yet.
                  </p>
                ) : (
                  <ul className="space-y-2 text-sm">
                    {(contactsQuery.data?.items ?? []).map((contact) => (
                      <li
                        key={contact.id}
                        className="flex items-center justify-between rounded-md border px-3 py-2"
                      >
                        <div>
                          <Link
                            href={`/crm/contacts/${contact.id}`}
                            className="font-medium text-primary hover:underline"
                          >
                            {contact.first_name} {contact.last_name}
                          </Link>
                          <p className="text-xs text-muted-foreground">
                            {contact.email ?? contact.job_title ?? "Contact"}
                          </p>
                        </div>
                        {contact.is_primary ? (
                          <span className="crm-tag-chip" data-color="blue">
                            Primary
                          </span>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            ) : null}
          </div>
        )}
      </div>
    </CrmRouteGuard>
  );
}
