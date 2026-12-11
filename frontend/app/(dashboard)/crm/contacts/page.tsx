"use client";

import { Plus, RefreshCw, Search, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/hooks/use-auth";
import {
  useAccounts,
  useContacts,
  useCreateContact,
  useCrmTags,
  useDeleteContact,
} from "@/hooks/use-crm";
import { parseCrmApiError } from "@/services/crm";

const PAGE_SIZE = 20;

export default function CrmContactsPage() {
  const { hasPermission } = useAuth();
  const canRead = hasPermission("crm:contacts:read");
  const canCreate = hasPermission("crm:contacts:create");
  const canDelete = hasPermission("crm:contacts:delete");
  const canReadAccounts = hasPermission("crm:accounts:read");
  const canReadTags =
    canRead || hasPermission("crm:leads:read") || hasPermission("crm:tags:manage");

  const [searchDraft, setSearchDraft] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [accountFilter, setAccountFilter] = useState("");
  const [tagFilter, setTagFilter] = useState("");
  const [offset, setOffset] = useState(0);

  const [showCreateForm, setShowCreateForm] = useState(false);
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

  const contactsQuery = useContacts(
    {
      account_id: accountFilter || undefined,
      q: searchQuery || undefined,
      tag_id: tagFilter || undefined,
      limit: PAGE_SIZE,
      offset,
    },
    canRead
  );
  const accountsQuery = useAccounts({ limit: 100, offset: 0 }, canRead && canReadAccounts);
  const tagsQuery = useCrmTags(canRead && canReadTags);
  const createMutation = useCreateContact();
  const deleteMutation = useDeleteContact();

  const accountMap = new Map(
    (accountsQuery.data?.items ?? []).map((acc) => [acc.id, acc.name])
  );

  function handleSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setOffset(0);
    setSearchQuery(searchDraft.trim());
  }

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFeedback(null);
    setFieldErrors({});
    try {
      await createMutation.mutateAsync({
        first_name: firstName.trim(),
        last_name: lastName.trim(),
        email: email.trim() || null,
        phone: phone.trim() || null,
        job_title: jobTitle.trim() || null,
        account_id: accountId || null,
        is_primary: isPrimary,
      });
      setFirstName("");
      setLastName("");
      setEmail("");
      setPhone("");
      setJobTitle("");
      setAccountId("");
      setIsPrimary(false);
      setShowCreateForm(false);
      setFeedback({ kind: "success", text: "Contact created." });
    } catch (error) {
      const parsed = parseCrmApiError(error, "Unable to create contact.");
      setFeedback({ kind: "error", text: parsed.summary });
      setFieldErrors(parsed.fieldErrors);
    }
  }

  async function handleDelete(contactId: string, fullName: string) {
    setFeedback(null);
    try {
      await deleteMutation.mutateAsync(contactId);
      setFeedback({ kind: "success", text: `Deleted contact "${fullName}".` });
    } catch (error) {
      setFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Unable to delete contact.").summary,
      });
    }
  }

  const items = contactsQuery.data?.items ?? [];
  const total = contactsQuery.data?.meta.total ?? 0;
  const startRow = total === 0 ? 0 : offset + 1;
  const endRow = Math.min(offset + items.length, total);

  return (
    <CrmRouteGuard permission="crm:contacts:read" title="CRM Contacts">
      <div className="space-y-6">
        <PageHeader
          title="CRM Contacts"
          description="People directory linked to customer companies."
          actions={
            canCreate ? (
              <Button
                type="button"
                size="sm"
                onClick={() => setShowCreateForm((prev) => !prev)}
              >
                <Plus className="h-4 w-4" aria-hidden="true" />
                <span>{showCreateForm ? "Hide Form" : "New Contact"}</span>
              </Button>
            ) : null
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

        {showCreateForm && canCreate ? (
          <form onSubmit={handleCreate} className="crm-surface space-y-4" noValidate>
            <h2 className="text-base font-semibold">Create Contact</h2>
            <div className="grid gap-4 md:grid-cols-3">
              <div className="space-y-1.5">
                <Label htmlFor="contactFirstName">First Name *</Label>
                <Input
                  id="contactFirstName"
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
                <Label htmlFor="contactLastName">Last Name *</Label>
                <Input
                  id="contactLastName"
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
                <Label htmlFor="contactEmail">Email</Label>
                <Input
                  id="contactEmail"
                  type="email"
                  value={email}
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
                <Label htmlFor="contactPhone">Phone</Label>
                <Input
                  id="contactPhone"
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="contactJobTitle">Job Title</Label>
                <Input
                  id="contactJobTitle"
                  value={jobTitle}
                  onChange={(e) => setJobTitle(e.target.value)}
                />
              </div>
              {canReadAccounts ? (
                <div className="space-y-1.5">
                  <Label htmlFor="contactAccountSelect">Company</Label>
                  <select
                    id="contactAccountSelect"
                    value={accountId}
                    onChange={(e) => setAccountId(e.target.value)}
                    className="crm-focus-ring flex h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                  >
                    <option value="">No company linked</option>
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
            <div className="flex gap-2">
              <Button type="submit" size="sm" disabled={createMutation.isPending}>
                {createMutation.isPending ? "Saving..." : "Save Contact"}
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setShowCreateForm(false)}
              >
                Cancel
              </Button>
            </div>
          </form>
        ) : null}

        <section className="crm-surface" aria-label="Contact Filters">
          <form onSubmit={handleSearch} className="grid gap-3 md:grid-cols-4">
            <div className="space-y-1.5 md:col-span-2">
              <Label htmlFor="contactSearch">Search Contacts</Label>
              <div className="flex gap-2">
                <Input
                  id="contactSearch"
                  type="search"
                  placeholder="Name or email..."
                  value={searchDraft}
                  onChange={(e) => setSearchDraft(e.target.value)}
                />
                <Button type="submit" variant="secondary" size="sm" aria-label="Search contacts">
                  <Search className="h-4 w-4" aria-hidden="true" />
                </Button>
              </div>
            </div>

            {canReadAccounts ? (
              <div className="space-y-1.5">
                <Label htmlFor="contactAccountFilter">Company</Label>
                <select
                  id="contactAccountFilter"
                  value={accountFilter}
                  onChange={(e) => {
                    setOffset(0);
                    setAccountFilter(e.target.value);
                  }}
                  className="crm-focus-ring flex h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                >
                  <option value="">All companies</option>
                  {(accountsQuery.data?.items ?? []).map((acc) => (
                    <option key={acc.id} value={acc.id}>
                      {acc.name}
                    </option>
                  ))}
                </select>
              </div>
            ) : null}

            {canReadTags ? (
              <div className="space-y-1.5">
                <Label htmlFor="contactTagFilter">Tag</Label>
                <select
                  id="contactTagFilter"
                  value={tagFilter}
                  onChange={(e) => {
                    setOffset(0);
                    setTagFilter(e.target.value);
                  }}
                  className="crm-focus-ring flex h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                >
                  <option value="">All tags</option>
                  {(tagsQuery.data ?? []).map((tag) => (
                    <option key={tag.id} value={tag.id}>
                      {tag.name}
                    </option>
                  ))}
                </select>
              </div>
            ) : null}
          </form>
        </section>

        {contactsQuery.isLoading ? (
          <div className="crm-surface space-y-3" aria-busy="true">
            <p className="text-sm text-muted-foreground">Loading contacts...</p>
            <div className="h-10 animate-pulse rounded bg-muted" />
          </div>
        ) : contactsQuery.isError ? (
          <div className="crm-alert-danger flex items-center justify-between gap-3 text-sm" role="alert">
            <span>
              {parseCrmApiError(contactsQuery.error, "Unable to load contacts.").summary}
            </span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void contactsQuery.refetch()}
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Retry</span>
            </Button>
          </div>
        ) : items.length === 0 ? (
          <section className="crm-surface space-y-2 text-center">
            <h2 className="text-base font-medium">No contacts found</h2>
            <p className="text-sm text-muted-foreground">
              Convert a lead or create a contact directly to populate your directory.
            </p>
          </section>
        ) : (
          <div className="crm-table-shell">
            <table className="w-full text-left text-sm" aria-label="CRM Contacts">
              <thead className="crm-table-head text-xs uppercase tracking-wide">
                <tr>
                  <th scope="col" className="px-4 py-3">Contact</th>
                  <th scope="col" className="px-4 py-3">Company</th>
                  <th scope="col" className="px-4 py-3">Job Title</th>
                  <th scope="col" className="px-4 py-3">Role</th>
                  <th scope="col" className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {items.map((contact) => {
                  const fullName = `${contact.first_name} ${contact.last_name}`;
                  return (
                    <tr key={contact.id} className="crm-table-row">
                      <td className="px-4 py-3">
                        <Link
                          href={`/crm/contacts/${contact.id}`}
                          className="font-medium text-primary hover:underline"
                        >
                          {fullName}
                        </Link>
                        {contact.email ? (
                          <p className="text-xs text-muted-foreground">{contact.email}</p>
                        ) : null}
                      </td>
                      <td className="px-4 py-3 text-muted-foreground">
                        {contact.account_id ? (
                          <Link
                            href={`/crm/accounts/${contact.account_id}`}
                            className="hover:underline"
                          >
                            {accountMap.get(contact.account_id) ?? "View Company"}
                          </Link>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="px-4 py-3 text-muted-foreground">
                        {contact.job_title ?? "—"}
                      </td>
                      <td className="px-4 py-3">
                        {contact.is_primary ? (
                          <span className="crm-tag-chip" data-color="blue">
                            Primary
                          </span>
                        ) : (
                          <span className="text-xs text-muted-foreground">Standard</span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="flex justify-end gap-2">
                          <Button asChild variant="outline" size="sm">
                            <Link href={`/crm/contacts/${contact.id}`}>View</Link>
                          </Button>
                          {canDelete ? (
                            <Button
                              type="button"
                              variant="destructive"
                              size="sm"
                              aria-label={`Delete ${fullName}`}
                              disabled={deleteMutation.isPending}
                              onClick={() => void handleDelete(contact.id, fullName)}
                            >
                              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Delete</span>
                            </Button>
                          ) : null}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>

            <div className="flex items-center justify-between border-t px-4 py-3 text-xs text-muted-foreground">
              <span>
                Showing {startRow}–{endRow} of {total} contacts
              </span>
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                >
                  Previous
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={offset + PAGE_SIZE >= total}
                  onClick={() => setOffset(offset + PAGE_SIZE)}
                >
                  Next
                </Button>
              </div>
            </div>
          </div>
        )}
      </div>
    </CrmRouteGuard>
  );
}
