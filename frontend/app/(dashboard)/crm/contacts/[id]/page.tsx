"use client";

import { Pencil, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { CrmTagChip } from "@/components/crm/status-badge";
import { PageHeader } from "@/components/layout/page-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/hooks/use-auth";
import {
  useAccounts,
  useContact,
  useDeleteContact,
  useDetachTag,
  useEntityTags,
  useUpdateContact,
} from "@/hooks/use-crm";
import { parseCrmApiError } from "@/services/crm";

export default function CrmContactDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const contactId = typeof params?.id === "string" ? params.id : "";

  const { hasPermission } = useAuth();
  const canRead = hasPermission("crm:contacts:read");
  const canUpdate = hasPermission("crm:contacts:update");
  const canDelete = hasPermission("crm:contacts:delete");
  const canReadAccounts = hasPermission("crm:accounts:read");
  const canReadTags =
    canRead || hasPermission("crm:leads:read") || hasPermission("crm:tags:manage");

  const contactQuery = useContact(contactId, Boolean(contactId && canRead));
  const accountsQuery = useAccounts({ limit: 100, offset: 0 }, Boolean(canRead && canReadAccounts));
  const tagsQuery = useEntityTags("contact", contactId, Boolean(contactId && canRead && canReadTags));

  const updateMutation = useUpdateContact(contactId);
  const deleteMutation = useDeleteContact();
  const detachTagMutation = useDetachTag();

  const [editing, setEditing] = useState(false);
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [jobTitle, setJobTitle] = useState("");
  const [accountId, setAccountId] = useState("");
  const [isPrimary, setIsPrimary] = useState(false);

  const [feedback, setFeedback] = useState<{
    kind: "success" | "error";
    text: string;
  } | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    const contact = contactQuery.data;
    if (!contact) return;
    setFirstName(contact.first_name);
    setLastName(contact.last_name);
    setEmail(contact.email ?? "");
    setPhone(contact.phone ?? "");
    setJobTitle(contact.job_title ?? "");
    setAccountId(contact.account_id ?? "");
    setIsPrimary(contact.is_primary);
  }, [contactQuery.data]);

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFeedback(null);
    setFieldErrors({});
    try {
      await updateMutation.mutateAsync({
        first_name: firstName.trim(),
        last_name: lastName.trim(),
        email: email.trim() || null,
        phone: phone.trim() || null,
        job_title: jobTitle.trim() || null,
        account_id: accountId || null,
        is_primary: isPrimary,
      });
      setEditing(false);
      setFeedback({ kind: "success", text: "Contact updated." });
    } catch (error) {
      const parsed = parseCrmApiError(error, "Unable to update contact.");
      setFeedback({ kind: "error", text: parsed.summary });
      setFieldErrors(parsed.fieldErrors);
    }
  }

  async function handleDelete() {
    if (!contactId) return;
    setFeedback(null);
    try {
      await deleteMutation.mutateAsync(contactId);
      router.push("/crm/contacts");
    } catch (error) {
      setFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Unable to delete contact.").summary,
      });
    }
  }

  async function handleDetachTag(tagId: string) {
    if (!contactId) return;
    setFeedback(null);
    try {
      await detachTagMutation.mutateAsync({
        entity_type: "contact",
        entity_id: contactId,
        tag_id: tagId,
      });
      setFeedback({ kind: "success", text: "Tag removed from contact." });
    } catch (error) {
      setFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Unable to remove tag.").summary,
      });
    }
  }

  const contact = contactQuery.data;
  const linkedAccountName = contact?.account_id
    ? (accountsQuery.data?.items.find((a) => a.id === contact.account_id)?.name ??
      "View Linked Company")
    : null;

  return (
    <CrmRouteGuard permission="crm:contacts:read" title="Contact Details">
      <div className="space-y-6">
        <PageHeader
          title={contact ? `${contact.first_name} ${contact.last_name}` : "Contact Details"}
          description="Contact profile, linked company, and edits."
          actions={
            <>
              <Button asChild variant="outline" size="sm">
                <Link href="/crm/contacts">Back to Contacts</Link>
              </Button>
              {contact && canUpdate ? (
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  onClick={() => setEditing((prev) => !prev)}
                >
                  <Pencil className="h-4 w-4" aria-hidden="true" />
                  <span>{editing ? "Cancel Edit" : "Edit Contact"}</span>
                </Button>
              ) : null}
              {contact && canDelete ? (
                <Button
                  type="button"
                  variant="destructive"
                  size="sm"
                  disabled={deleteMutation.isPending}
                  onClick={() => void handleDelete()}
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                  <span>Delete Contact</span>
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

        {contactQuery.isLoading ? (
          <div className="crm-surface text-sm text-muted-foreground" aria-busy="true">
            Loading contact details...
          </div>
        ) : contactQuery.isError || !contact ? (
          <div className="crm-alert-danger text-sm" role="alert">
            {parseCrmApiError(contactQuery.error, "Contact not found.").summary}
          </div>
        ) : editing ? (
          <form onSubmit={handleSave} className="crm-surface space-y-4" noValidate>
            <h2 className="text-base font-semibold">Edit Contact</h2>
            <div className="grid gap-4 md:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="editConFirstName">First Name *</Label>
                <Input
                  id="editConFirstName"
                  value={firstName}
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
                <Label htmlFor="editConLastName">Last Name *</Label>
                <Input
                  id="editConLastName"
                  value={lastName}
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
                <Label htmlFor="editConEmail">Email</Label>
                <Input
                  id="editConEmail"
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="editConPhone">Phone</Label>
                <Input
                  id="editConPhone"
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="editConJobTitle">Job Title</Label>
                <Input
                  id="editConJobTitle"
                  value={jobTitle}
                  onChange={(e) => setJobTitle(e.target.value)}
                />
              </div>
              {canReadAccounts ? (
                <div className="space-y-1.5">
                  <Label htmlFor="editConAccount">Company</Label>
                  <select
                    id="editConAccount"
                    value={accountId}
                    onChange={(e) => setAccountId(e.target.value)}
                    className="crm-focus-ring flex h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                  >
                    <option value="">Unlinked</option>
                    {(accountsQuery.data?.items ?? []).map((acc) => (
                      <option key={acc.id} value={acc.id}>
                        {acc.name}
                      </option>
                    ))}
                  </select>
                </div>
              ) : null}
            </div>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={isPrimary}
                onChange={(e) => setIsPrimary(e.target.checked)}
              />
              <span>Primary contact</span>
            </label>
            <Button type="submit" size="sm" disabled={updateMutation.isPending}>
              {updateMutation.isPending ? "Saving..." : "Save Changes"}
            </Button>
          </form>
        ) : (
          <section className="crm-surface space-y-4">
            <h2 className="border-b pb-3 text-base font-semibold">Contact Profile</h2>
            <dl className="grid gap-4 text-sm sm:grid-cols-2">
              <div>
                <dt className="text-xs text-muted-foreground">Email</dt>
                <dd className="font-medium">{contact.email ?? "—"}</dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Phone</dt>
                <dd className="font-medium">{contact.phone ?? "—"}</dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Job Title</dt>
                <dd className="font-medium">{contact.job_title ?? "—"}</dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Company</dt>
                <dd className="font-medium">
                  {contact.account_id ? (
                    <Link
                      href={`/crm/accounts/${contact.account_id}`}
                      className="text-primary underline"
                    >
                      {linkedAccountName}
                    </Link>
                  ) : (
                    "—"
                  )}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Primary Contact</dt>
                <dd className="font-medium">{contact.is_primary ? "Yes" : "No"}</dd>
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
                        onRemove={canUpdate ? () => void handleDetachTag(tag.id) : undefined}
                        removeDisabled={detachTagMutation.isPending}
                      />
                    ))
                  )}
                </div>
              </div>
            ) : null}
          </section>
        )}
      </div>
    </CrmRouteGuard>
  );
}
