"use client";

import { Plus, Tag as TagIcon, Tags, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";

import { CrmAccessDenied } from "@/components/crm/access-denied";
import { CrmTagChip } from "@/components/crm/status-badge";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import {
  useCreateLeadSource,
  useCreateTag,
  useCrmTags,
  useDeleteLeadSource,
  useDeleteTag,
  useLeadSources,
  useUpdateLeadSource,
} from "@/hooks/use-crm";
import { parseCrmApiError } from "@/services/crm";
import { toast } from "@/stores/toast-store";
import type { CrmTag, LeadSource } from "@/types/crm";

const TAG_COLOR_OPTIONS = ["slate", "blue", "emerald", "amber", "rose", "violet"] as const;
const SOURCE_CODE_PATTERN = "[a-z0-9][a-z0-9_\\-]*";

const TAG_SWATCH_TOKENS: Record<string, string> = {
  slate: "hsl(var(--muted-foreground))",
  blue: "hsl(var(--primary))",
  emerald: "hsl(var(--success))",
  amber: "hsl(var(--warning))",
  rose: "hsl(var(--destructive))",
  violet: "hsl(var(--teal))",
};

function tagSwatchColor(color?: string | null): string {
  return TAG_SWATCH_TOKENS[(color ?? "slate").toLowerCase()] ?? "hsl(var(--muted-foreground))";
}

export default function CrmSettingsPage() {
  const { context, hasPermission } = useAuth();
  const canManageSources = hasPermission("crm:lead_sources:manage");
  const canManageTags = hasPermission("crm:tags:manage");

  const sourcesQuery = useLeadSources(true, canManageSources);
  const tagsQuery = useCrmTags(canManageTags);

  const createSourceMutation = useCreateLeadSource();
  const updateSourceMutation = useUpdateLeadSource();
  const deleteSourceMutation = useDeleteLeadSource();

  const createTagMutation = useCreateTag();
  const deleteTagMutation = useDeleteTag();

  const [sourceName, setSourceName] = useState("");
  const [sourceCode, setSourceCode] = useState("");
  const [tagName, setTagName] = useState("");
  const [tagColor, setTagColor] = useState<string>("slate");

  const [statusMessage, setStatusMessage] = useState("");
  const [mutationError, setMutationError] = useState<string | null>(null);

  const [confirmDeactivateSource, setConfirmDeactivateSource] = useState<LeadSource | null>(null);
  const [confirmDeleteSource, setConfirmDeleteSource] = useState<LeadSource | null>(null);
  const [confirmDeleteTag, setConfirmDeleteTag] = useState<CrmTag | null>(null);

  if (!context?.active_organization || (!canManageSources && !canManageTags)) {
    return (
      <CrmAccessDenied
        title="CRM Sources & Tags"
        requiredPermission="crm:lead_sources:manage or crm:tags:manage"
      />
    );
  }

  function announceSuccess(text: string) {
    setMutationError(null);
    setStatusMessage(text);
    toast({ title: text, variant: "success" });
  }

  async function handleCreateSource(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setMutationError(null);
    try {
      await createSourceMutation.mutateAsync({
        name: sourceName.trim(),
        code: sourceCode.trim().toLowerCase(),
        is_active: true,
      });
      setSourceName("");
      setSourceCode("");
      announceSuccess("Lead source created.");
    } catch (error) {
      setMutationError(parseCrmApiError(error, "Unable to create lead source.").summary);
    }
  }

  async function handleToggleSource(sourceId: string, currentActive: boolean) {
    setMutationError(null);
    try {
      await updateSourceMutation.mutateAsync({
        sourceId,
        payload: { is_active: !currentActive },
      });
      announceSuccess("Lead source status updated.");
    } catch (error) {
      setMutationError(parseCrmApiError(error, "Unable to update lead source.").summary);
    } finally {
      setConfirmDeactivateSource(null);
    }
  }

  async function handleDeleteSource(sourceId: string, name: string) {
    setMutationError(null);
    try {
      await deleteSourceMutation.mutateAsync(sourceId);
      announceSuccess(`Deleted lead source "${name}".`);
    } catch (error) {
      setMutationError(parseCrmApiError(error, "Unable to delete lead source.").summary);
    } finally {
      setConfirmDeleteSource(null);
    }
  }

  async function handleCreateTag(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setMutationError(null);
    try {
      await createTagMutation.mutateAsync({
        name: tagName.trim(),
        color: tagColor,
      });
      setTagName("");
      setTagColor("slate");
      announceSuccess("CRM tag created.");
    } catch (error) {
      setMutationError(parseCrmApiError(error, "Unable to create tag.").summary);
    }
  }

  async function handleDeleteTag(tagId: string, name: string) {
    setMutationError(null);
    try {
      await deleteTagMutation.mutateAsync(tagId);
      announceSuccess(`Deleted tag "${name}".`);
    } catch (error) {
      setMutationError(parseCrmApiError(error, "Unable to delete tag.").summary);
    } finally {
      setConfirmDeleteTag(null);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "CRM", href: "/crm/leads" },
              { label: "Sources & Tags" },
            ]}
          />
        }
        title="CRM Sources & Tags"
        description="Configure tenant acquisition channels and shared CRM classification tags."
      />

      {statusMessage ? (
        <p className="sr-only" role="status">
          {statusMessage}
        </p>
      ) : null}

      {mutationError ? (
        <ErrorState
          title=""
          message={mutationError}
          onRetry={() => setMutationError(null)}
          retryLabel="Dismiss"
        />
      ) : null}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {canManageSources ? (
          <Card aria-label="Lead Sources Management">
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <CardTitle>Lead Sources</CardTitle>
                  <CardDescription>Attribution channels available on leads.</CardDescription>
                </div>
                {sourcesQuery.data ? (
                  <Badge variant="outline">{sourcesQuery.data.length} sources</Badge>
                ) : null}
              </div>
            </CardHeader>
            <CardContent className="space-y-5">
              <form onSubmit={handleCreateSource} className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <div className="min-w-0 space-y-1.5">
                  <Label htmlFor="sourceName">Name *</Label>
                  <Input
                    id="sourceName"
                    placeholder="Partner Referral"
                    value={sourceName}
                    onChange={(e) => setSourceName(e.target.value)}
                    required
                  />
                </div>
                <div className="min-w-0 space-y-1.5">
                  <Label htmlFor="sourceCode">Code *</Label>
                  <Input
                    id="sourceCode"
                    placeholder="partner-referral"
                    pattern={SOURCE_CODE_PATTERN}
                    minLength={2}
                    maxLength={40}
                    value={sourceCode}
                    onChange={(e) => setSourceCode(e.target.value)}
                    required
                  />
                </div>
                <div className="flex items-end">
                  <Button
                    type="submit"
                    size="sm"
                    className="w-full"
                    disabled={createSourceMutation.isPending}
                  >
                    <Plus className="h-4 w-4" aria-hidden="true" />
                    <span>Add Source</span>
                  </Button>
                </div>
              </form>

              <div className="border-t border-border pt-4">
                {sourcesQuery.isLoading ? (
                  <div className="space-y-2.5" aria-busy="true" aria-label="Loading lead sources">
                    <p className="sr-only">Loading lead sources…</p>
                    <Skeleton className="h-12 w-full" />
                    <Skeleton className="h-12 w-full" />
                    <Skeleton className="h-12 w-full" />
                  </div>
                ) : sourcesQuery.isError ? (
                  <ErrorState
                    title=""
                    message={parseCrmApiError(sourcesQuery.error, "Unable to load lead sources.").summary}
                    onRetry={() => void sourcesQuery.refetch()}
                    retryLabel="Retry"
                  />
                ) : (sourcesQuery.data ?? []).length === 0 ? (
                  <EmptyState
                    title="No lead sources defined"
                    description="Add an acquisition source above to categorize incoming leads."
                    icon={<Tags className="h-5 w-5" />}
                  />
                ) : (
                  <ul className="space-y-2.5">
                    {(sourcesQuery.data ?? []).map((source) => (
                      <li
                        key={source.id}
                        className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface-subtle px-3.5 py-2.5 text-sm"
                      >
                        <div className="min-w-0">
                          <p className="truncate font-medium text-foreground">{source.name}</p>
                          <p className="truncate font-mono text-xs text-muted-foreground">
                            {source.code}
                          </p>
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge
                            variant={source.is_active ? "success" : "secondary"}
                            aria-label={`Lead source status: ${source.is_active ? "active" : "inactive"}`}
                          >
                            {source.is_active ? "Active" : "Inactive"}
                          </Badge>
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            disabled={updateSourceMutation.isPending}
                            onClick={() => {
                              if (source.is_active) {
                                setConfirmDeactivateSource(source);
                              } else {
                                void handleToggleSource(source.id, source.is_active);
                              }
                            }}
                          >
                            {source.is_active ? "Deactivate" : "Activate"}
                          </Button>
                          <Button
                            type="button"
                            variant="danger"
                            size="sm"
                            aria-label={`Delete source ${source.name}`}
                            disabled={deleteSourceMutation.isPending}
                            onClick={() => setConfirmDeleteSource(source)}
                          >
                            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                          </Button>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </CardContent>
          </Card>
        ) : null}

        {canManageTags ? (
          <Card aria-label="CRM Tags Management">
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <CardTitle>CRM Tags</CardTitle>
                  <CardDescription>Shared labels for leads, contacts, companies, and deals.</CardDescription>
                </div>
                {tagsQuery.data ? <Badge variant="outline">{tagsQuery.data.length} tags</Badge> : null}
              </div>
            </CardHeader>
            <CardContent className="space-y-5">
              <form onSubmit={handleCreateTag} className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <div className="min-w-0 space-y-1.5">
                  <Label htmlFor="tagName">Tag Name *</Label>
                  <Input
                    id="tagName"
                    placeholder="Enterprise"
                    value={tagName}
                    onChange={(e) => setTagName(e.target.value)}
                    required
                  />
                </div>
                <div className="min-w-0 space-y-1.5">
                  <Label htmlFor="tagColor">Color</Label>
                  <div className="flex items-center gap-2">
                    <span
                      className="h-4 w-4 shrink-0 rounded-full border border-border"
                      style={{ backgroundColor: tagSwatchColor(tagColor) }}
                      aria-hidden="true"
                    />
                    <Select
                      id="tagColor"
                      value={tagColor}
                      onChange={(e) => setTagColor(e.target.value)}
                    >
                      {TAG_COLOR_OPTIONS.map((color) => (
                        <option key={color} value={color}>
                          {color}
                        </option>
                      ))}
                    </Select>
                  </div>
                </div>
                <div className="flex items-end">
                  <Button
                    type="submit"
                    size="sm"
                    className="w-full"
                    disabled={createTagMutation.isPending}
                  >
                    <Plus className="h-4 w-4" aria-hidden="true" />
                    <span>Add Tag</span>
                  </Button>
                </div>
              </form>

              <div className="border-t border-border pt-4">
                {tagsQuery.isLoading ? (
                  <div className="space-y-2.5" aria-busy="true" aria-label="Loading CRM tags">
                    <p className="sr-only">Loading CRM tags…</p>
                    <Skeleton className="h-11 w-full" />
                    <Skeleton className="h-11 w-full" />
                    <Skeleton className="h-11 w-full" />
                  </div>
                ) : tagsQuery.isError ? (
                  <ErrorState
                    title=""
                    message={parseCrmApiError(tagsQuery.error, "Unable to load CRM tags.").summary}
                    onRetry={() => void tagsQuery.refetch()}
                    retryLabel="Retry"
                  />
                ) : (tagsQuery.data ?? []).length === 0 ? (
                  <EmptyState
                    title="No CRM tags created yet"
                    description="Create reusable colored tags above to classify CRM records."
                    icon={<TagIcon className="h-5 w-5" />}
                  />
                ) : (
                  <ul className="space-y-2.5">
                    {(tagsQuery.data ?? []).map((tag) => (
                      <li
                        key={tag.id}
                        className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface-subtle px-3.5 py-2.5 text-sm"
                      >
                        <div className="flex min-w-0 items-center gap-2.5">
                          <span
                            className="h-3 w-3 shrink-0 rounded-full border border-border"
                            style={{ backgroundColor: tagSwatchColor(tag.color) }}
                            aria-hidden="true"
                          />
                          <CrmTagChip tag={tag} />
                          <span className="type-supporting capitalize">{tag.color}</span>
                        </div>
                        <Button
                          type="button"
                          variant="danger"
                          size="sm"
                          aria-label={`Delete tag ${tag.name}`}
                          disabled={deleteTagMutation.isPending}
                          onClick={() => setConfirmDeleteTag(tag)}
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </Button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </CardContent>
          </Card>
        ) : null}
      </div>

      <ConfirmDialog
        open={Boolean(confirmDeactivateSource)}
        onClose={() => setConfirmDeactivateSource(null)}
        onConfirm={() => {
          if (confirmDeactivateSource) {
            void handleToggleSource(confirmDeactivateSource.id, confirmDeactivateSource.is_active);
          }
        }}
        title="Deactivate lead source"
        description={`Deactivate "${confirmDeactivateSource?.name ?? ""}"? Inactive sources will no longer appear when creating new leads.`}
        confirmLabel="Deactivate"
        variant="danger"
        loading={updateSourceMutation.isPending}
      />

      <ConfirmDialog
        open={Boolean(confirmDeleteSource)}
        onClose={() => setConfirmDeleteSource(null)}
        onConfirm={() => {
          if (confirmDeleteSource) {
            void handleDeleteSource(confirmDeleteSource.id, confirmDeleteSource.name);
          }
        }}
        title="Delete lead source"
        description={`Delete "${confirmDeleteSource?.name ?? ""}"? Sources in use may be blocked by the server.`}
        confirmLabel="Delete source"
        variant="danger"
        loading={deleteSourceMutation.isPending}
      />

      <ConfirmDialog
        open={Boolean(confirmDeleteTag)}
        onClose={() => setConfirmDeleteTag(null)}
        onConfirm={() => {
          if (confirmDeleteTag) {
            void handleDeleteTag(confirmDeleteTag.id, confirmDeleteTag.name);
          }
        }}
        title="Delete CRM tag"
        description={`Delete tag "${confirmDeleteTag?.name ?? ""}"? This removes it from future selection lists.`}
        confirmLabel="Delete tag"
        variant="danger"
        loading={deleteTagMutation.isPending}
      />
    </div>
  );
}
