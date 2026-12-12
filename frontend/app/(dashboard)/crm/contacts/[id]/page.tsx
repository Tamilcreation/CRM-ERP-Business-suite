"use client";

import { Pencil, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { RecordTimelinePanel } from "@/components/crm/record-timeline-panel";
import { useEffect, useState, type FormEvent } from "react";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { CrmTagChip } from "@/components/crm/status-badge";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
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
import { ConfirmDialog } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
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
import { toast } from "@/stores/toast-store";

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

  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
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
    setActionError(null);
    setStatusMessage(null);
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
      setStatusMessage("Contact updated.");
      toast({ title: "Contact updated.", variant: "success" });
    } catch (error) {
      const parsed = parseCrmApiError(error, "Unable to update contact.");
      setActionError(parsed.summary);
      setFieldErrors(parsed.fieldErrors);
    }
  }

  async function handleDelete() {
    if (!contactId) return;
    setActionError(null);
    setStatusMessage(null);
    try {
      await deleteMutation.mutateAsync(contactId);
      setConfirmDeleteOpen(false);
      toast({ title: "Contact deleted.", variant: "success" });
      router.push("/crm/contacts");
    } catch (error) {
      setConfirmDeleteOpen(false);
      setActionError(parseCrmApiError(error, "Unable to delete contact.").summary);
    }
  }

  async function handleDetachTag(tagId: string) {
    if (!contactId) return;
    setActionError(null);
    setStatusMessage(null);
    try {
      await detachTagMutation.mutateAsync({
        entity_type: "contact",
        entity_id: contactId,
        tag_id: tagId,
      });
      setStatusMessage("Tag removed from contact.");
      toast({ title: "Tag removed from contact.", variant: "success" });
    } catch (error) {
      setActionError(parseCrmApiError(error, "Unable to remove tag.").summary);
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
          breadcrumbs={
            <Breadcrumbs
              items={[
                { label: "CRM", href: "/crm/deals" },
                { label: "Contacts", href: "/crm/contacts" },
                { label: "Details" },
              ]}
            />
          }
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
                  variant="danger"
                  size="sm"
                  disabled={deleteMutation.isPending}
                  onClick={() => setConfirmDeleteOpen(true)}
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                  <span>Delete Contact</span>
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

        {actionError ? <ErrorState title="" message={actionError} /> : null}

        {contactQuery.isLoading ? (
          <Card aria-busy="true" aria-label="Loading contact details">
            <p className="sr-only">Loading contact details...</p>
            <CardHeader>
              <Skeleton className="h-5 w-40" />
            </CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-2">
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </CardContent>
          </Card>
        ) : contactQuery.isError || !contact ? (
          <ErrorState
            title=""
            message={parseCrmApiError(contactQuery.error, "Contact not found.").summary}
            onRetry={() => void contactQuery.refetch()}
            retryLabel="Retry"
          />
        ) : editing ? (
          <Card>
            <form onSubmit={handleSave} noValidate>
              <CardHeader>
                <CardTitle>Edit Contact</CardTitle>
                <CardDescription>Update person details and linked company assignment.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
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
                      <Select
                        id="editConAccount"
                        value={accountId}
                        onChange={(e) => setAccountId(e.target.value)}
                      >
                        <option value="">Unlinked</option>
                        {(accountsQuery.data?.items ?? []).map((acc) => (
                          <option key={acc.id} value={acc.id}>
                            {acc.name}
                          </option>
                        ))}
                      </Select>
                    </div>
                  ) : null}
                </div>
                <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 text-sm text-foreground sm:min-h-0">
                  <input
                    type="checkbox"
                    checked={isPrimary}
                    onChange={(e) => setIsPrimary(e.target.checked)}
                    className="h-4 w-4 rounded border-border-strong accent-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  />
                  <span>Primary contact</span>
                </label>
              </CardContent>
              <CardFooter className="justify-end">
                <Button type="button" variant="outline" size="sm" onClick={() => setEditing(false)}>
                  Cancel
                </Button>
                <Button type="submit" size="sm" disabled={updateMutation.isPending}>
                  {updateMutation.isPending ? "Saving..." : "Save Changes"}
                </Button>
              </CardFooter>
            </form>
          </Card>
        ) : (
          <Card>
            <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 space-y-0 border-b border-border pb-4">
              <CardTitle>Contact Profile</CardTitle>
              {contact.is_primary ? (
                <Badge variant="teal">Primary</Badge>
              ) : (
                <Badge variant="secondary">Standard</Badge>
              )}
            </CardHeader>
            <CardContent className="space-y-5 pt-5">
              <dl className="grid gap-4 text-sm sm:grid-cols-2">
                <div>
                  <dt className="type-supporting">Email</dt>
                  <dd className="mt-0.5 font-medium text-foreground">{contact.email ?? "—"}</dd>
                </div>
                <div>
                  <dt className="type-supporting">Phone</dt>
                  <dd className="mt-0.5 font-medium text-foreground">{contact.phone ?? "—"}</dd>
                </div>
                <div>
                  <dt className="type-supporting">Job Title</dt>
                  <dd className="mt-0.5 font-medium text-foreground">{contact.job_title ?? "—"}</dd>
                </div>
                <div>
                  <dt className="type-supporting">Company</dt>
                  <dd className="mt-0.5 font-medium text-foreground">
                    {contact.account_id ? (
                      <Link
                        href={`/crm/accounts/${contact.account_id}`}
                        className="text-primary hover:underline"
                      >
                        {linkedAccountName}
                      </Link>
                    ) : (
                      "—"
                    )}
                  </dd>
                </div>
                <div>
                  <dt className="type-supporting">Primary Contact</dt>
                  <dd className="mt-0.5 font-medium text-foreground">
                    {contact.is_primary ? "Yes" : "No"}
                  </dd>
                </div>
              </dl>

              {canReadTags ? (
                <div className="space-y-2 border-t border-border pt-4">
                  <h3 className="type-table-header">Tags</h3>
                  <div className="flex flex-wrap gap-2">
                    {(tagsQuery.data ?? []).length === 0 ? (
                      <span className="type-supporting">No tags</span>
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
            </CardContent>
          </Card>
        )}
        {contact && <RecordTimelinePanel entityType="contact" entityId={contact.id} />}
      </div>

      <ConfirmDialog
        open={confirmDeleteOpen}
        onClose={() => {
          if (!deleteMutation.isPending) setConfirmDeleteOpen(false);
        }}
        onConfirm={() => void handleDelete()}
        title="Delete contact"
        description={
          contact
            ? `Are you sure you want to delete "${contact.first_name} ${contact.last_name}"?`
            : "Are you sure you want to delete this contact?"
        }
        confirmLabel="Delete"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </CrmRouteGuard>
  );
}
