"use client";

import { Plus, Trash2, Users } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import { CrmRouteGuard } from "@/components/crm/crm-route-guard";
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
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog } from "@/components/ui/modal";
import { Pagination } from "@/components/ui/pagination";
import { SearchField } from "@/components/ui/search-field";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import {
  useAccounts,
  useContacts,
  useCreateContact,
  useCrmTags,
  useDeleteContact,
} from "@/hooks/use-crm";
import { parseCrmApiError } from "@/services/crm";
import { toast } from "@/stores/toast-store";
import type { CrmContact } from "@/types/crm";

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

  const [actionError, setActionError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [deleteTarget, setDeleteTarget] = useState<{ id: string; fullName: string } | null>(null);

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

  const accountMap = new Map((accountsQuery.data?.items ?? []).map((acc) => [acc.id, acc.name]));

  function handleSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setOffset(0);
    setSearchQuery(searchDraft.trim());
  }

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setActionError(null);
    setStatusMessage(null);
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
      setStatusMessage("Contact created.");
      toast({ title: "Contact created.", variant: "success" });
    } catch (error) {
      const parsed = parseCrmApiError(error, "Unable to create contact.");
      setActionError(parsed.summary);
      setFieldErrors(parsed.fieldErrors);
    }
  }

  async function handleDeleteConfirm() {
    if (!deleteTarget) return;
    setActionError(null);
    setStatusMessage(null);
    try {
      await deleteMutation.mutateAsync(deleteTarget.id);
      const msg = `Deleted contact "${deleteTarget.fullName}".`;
      setDeleteTarget(null);
      setStatusMessage(msg);
      toast({ title: msg, variant: "success" });
    } catch (error) {
      setDeleteTarget(null);
      setActionError(parseCrmApiError(error, "Unable to delete contact.").summary);
    }
  }

  const items = contactsQuery.data?.items ?? [];
  const total = contactsQuery.data?.meta.total ?? 0;

  const columns: DataTableColumn<CrmContact>[] = [
    {
      key: "contact",
      header: "Contact",
      cell: (contact) => {
        const fullName = `${contact.first_name} ${contact.last_name}`;
        return (
          <div className="min-w-0">
            <Link
              href={`/crm/contacts/${contact.id}`}
              className="font-medium text-primary hover:underline"
            >
              {fullName}
            </Link>
            {contact.email ? (
              <p className="type-supporting truncate">{contact.email}</p>
            ) : null}
          </div>
        );
      },
    },
    {
      key: "company",
      header: "Company",
      className: "text-muted-foreground",
      cell: (contact) =>
        contact.account_id ? (
          <Link href={`/crm/accounts/${contact.account_id}`} className="hover:underline">
            {accountMap.get(contact.account_id) ?? "View Company"}
          </Link>
        ) : (
          "—"
        ),
    },
    {
      key: "job_title",
      header: "Job Title",
      className: "text-muted-foreground",
      cell: (contact) => contact.job_title ?? "—",
    },
    {
      key: "role",
      header: "Role",
      cell: (contact) =>
        contact.is_primary ? (
          <Badge variant="teal">Primary</Badge>
        ) : (
          <span className="type-supporting">Standard</span>
        ),
    },
    {
      key: "actions",
      header: "Actions",
      align: "right",
      cell: (contact) => {
        const fullName = `${contact.first_name} ${contact.last_name}`;
        return (
          <div className="flex justify-end gap-2">
            <Button asChild variant="outline" size="sm">
              <Link href={`/crm/contacts/${contact.id}`}>View</Link>
            </Button>
            {canDelete ? (
              <Button
                type="button"
                variant="danger"
                size="sm"
                aria-label={`Delete ${fullName}`}
                disabled={deleteMutation.isPending}
                onClick={() => setDeleteTarget({ id: contact.id, fullName })}
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Delete</span>
              </Button>
            ) : null}
          </div>
        );
      },
    },
  ];

  return (
    <CrmRouteGuard permission="crm:contacts:read" title="CRM Contacts">
      <div className="space-y-6">
        <PageHeader
          breadcrumbs={
            <Breadcrumbs items={[{ label: "CRM", href: "/crm/deals" }, { label: "Contacts" }]} />
          }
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

        {statusMessage ? (
          <p className="sr-only" role="status" aria-live="polite">
            {statusMessage}
          </p>
        ) : null}

        {actionError ? <ErrorState title="" message={actionError} /> : null}

        {showCreateForm && canCreate ? (
          <Card>
            <form onSubmit={handleCreate} noValidate>
              <CardHeader>
                <CardTitle>Create Contact</CardTitle>
                <CardDescription>
                  Add a contact person and optionally link them to a company.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-5">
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
                      <Select
                        id="contactAccountSelect"
                        value={accountId}
                        onChange={(e) => setAccountId(e.target.value)}
                      >
                        <option value="">No company linked</option>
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
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setShowCreateForm(false)}
                >
                  Cancel
                </Button>
                <Button type="submit" size="sm" disabled={createMutation.isPending}>
                  {createMutation.isPending ? "Saving..." : "Save Contact"}
                </Button>
              </CardFooter>
            </form>
          </Card>
        ) : null}

        <FilterToolbar label="Contact Filters">
          <form onSubmit={handleSearch} className="grid w-full gap-3 md:grid-cols-4">
            <div className="space-y-1.5 md:col-span-2">
              <Label htmlFor="contactSearch">Search Contacts</Label>
              <div className="flex gap-2">
                <SearchField
                  id="contactSearch"
                  placeholder="Name or email..."
                  value={searchDraft}
                  onChange={(e) => setSearchDraft(e.target.value)}
                  onClear={
                    searchDraft || searchQuery
                      ? () => {
                          setSearchDraft("");
                          setOffset(0);
                          setSearchQuery("");
                        }
                      : undefined
                  }
                />
                <Button type="submit" variant="secondary" size="sm" aria-label="Search contacts">
                  Search
                </Button>
              </div>
            </div>

            {canReadAccounts ? (
              <div className="space-y-1.5">
                <Label htmlFor="contactAccountFilter">Company</Label>
                <Select
                  id="contactAccountFilter"
                  value={accountFilter}
                  onChange={(e) => {
                    setOffset(0);
                    setAccountFilter(e.target.value);
                  }}
                >
                  <option value="">All companies</option>
                  {(accountsQuery.data?.items ?? []).map((acc) => (
                    <option key={acc.id} value={acc.id}>
                      {acc.name}
                    </option>
                  ))}
                </Select>
              </div>
            ) : null}

            {canReadTags ? (
              <div className="space-y-1.5">
                <Label htmlFor="contactTagFilter">Tag</Label>
                <Select
                  id="contactTagFilter"
                  value={tagFilter}
                  onChange={(e) => {
                    setOffset(0);
                    setTagFilter(e.target.value);
                  }}
                >
                  <option value="">All tags</option>
                  {(tagsQuery.data ?? []).map((tag) => (
                    <option key={tag.id} value={tag.id}>
                      {tag.name}
                    </option>
                  ))}
                </Select>
              </div>
            ) : null}
          </form>
        </FilterToolbar>

        {contactsQuery.isLoading ? (
          <Card aria-busy="true" aria-label="Loading contacts">
            <CardContent className="space-y-3 pt-5">
              <p className="sr-only">Loading contacts...</p>
              <Skeleton className="h-9 w-full" />
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </CardContent>
          </Card>
        ) : contactsQuery.isError ? (
          <ErrorState
            title=""
            message={parseCrmApiError(contactsQuery.error, "Unable to load contacts.").summary}
            onRetry={() => void contactsQuery.refetch()}
            retryLabel="Retry"
          />
        ) : (
          <DataTable
            ariaLabel="CRM Contacts"
            scrollRegionLabel="Scrollable contact results"
            columns={columns}
            rows={items}
            rowKey={(contact) => contact.id}
            minWidthClassName="min-w-[42rem]"
            emptyState={
              <EmptyState
                icon={<Users className="h-5 w-5" />}
                title="No contacts found"
                description="Convert a lead or create a contact directly to populate your directory."
                action={
                  canCreate ? (
                    <Button type="button" size="sm" onClick={() => setShowCreateForm(true)}>
                      <Plus className="h-4 w-4" aria-hidden="true" />
                      <span>New Contact</span>
                    </Button>
                  ) : undefined
                }
              />
            }
            footer={
              total > 0 ? (
                <Pagination
                  total={total}
                  offset={offset}
                  limit={PAGE_SIZE}
                  visibleCount={items.length}
                  itemLabel="contacts"
                  onOffsetChange={setOffset}
                />
              ) : undefined
            }
          />
        )}
      </div>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => {
          if (!deleteMutation.isPending) setDeleteTarget(null);
        }}
        onConfirm={() => void handleDeleteConfirm()}
        title="Delete contact"
        description={
          deleteTarget
            ? `Are you sure you want to delete "${deleteTarget.fullName}"?`
            : "Are you sure you want to delete this contact?"
        }
        confirmLabel="Delete"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </CrmRouteGuard>
  );
}
