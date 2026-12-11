"use client";

import { Plus, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";

import { CrmAccessDenied } from "@/components/crm/access-denied";
import { CrmStatusBadge, CrmTagChip } from "@/components/crm/status-badge";
import { PageHeader } from "@/components/layout/page-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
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

const TAG_COLOR_OPTIONS = ["slate", "blue", "emerald", "amber", "rose", "violet"] as const;

export default function CrmSettingsPage() {
  const { context, hasPermission } = useAuth();
  const canManageSources = hasPermission("crm:lead_sources:manage");
  const canManageTags = hasPermission("crm:tags:manage");
  const canReadLists = hasPermission("crm:leads:read");

  const sourcesQuery = useLeadSources(true, canManageSources && canReadLists);
  const tagsQuery = useCrmTags(canManageTags && canReadLists);

  const createSourceMutation = useCreateLeadSource();
  const updateSourceMutation = useUpdateLeadSource();
  const deleteSourceMutation = useDeleteLeadSource();

  const createTagMutation = useCreateTag();
  const deleteTagMutation = useDeleteTag();

  const [sourceName, setSourceName] = useState("");
  const [sourceCode, setSourceCode] = useState("");
  const [tagName, setTagName] = useState("");
  const [tagColor, setTagColor] = useState<string>("slate");

  const [feedback, setFeedback] = useState<{
    kind: "success" | "error";
    text: string;
  } | null>(null);

  if (!context?.active_organization || (!canManageSources && !canManageTags)) {
    return (
      <CrmAccessDenied
        title="CRM Sources & Tags"
        requiredPermission="crm:lead_sources:manage or crm:tags:manage"
      />
    );
  }

  async function handleCreateSource(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFeedback(null);
    try {
      await createSourceMutation.mutateAsync({
        name: sourceName.trim(),
        code: sourceCode.trim().toLowerCase(),
        is_active: true,
      });
      setSourceName("");
      setSourceCode("");
      setFeedback({ kind: "success", text: "Lead source created." });
    } catch (error) {
      setFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Unable to create lead source.").summary,
      });
    }
  }

  async function handleToggleSource(sourceId: string, currentActive: boolean) {
    setFeedback(null);
    try {
      await updateSourceMutation.mutateAsync({
        sourceId,
        payload: { is_active: !currentActive },
      });
      setFeedback({ kind: "success", text: "Lead source status updated." });
    } catch (error) {
      setFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Unable to update lead source.").summary,
      });
    }
  }

  async function handleDeleteSource(sourceId: string, name: string) {
    setFeedback(null);
    try {
      await deleteSourceMutation.mutateAsync(sourceId);
      setFeedback({ kind: "success", text: `Deleted lead source "${name}".` });
    } catch (error) {
      setFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Unable to delete lead source.").summary,
      });
    }
  }

  async function handleCreateTag(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFeedback(null);
    try {
      await createTagMutation.mutateAsync({
        name: tagName.trim(),
        color: tagColor,
      });
      setTagName("");
      setTagColor("slate");
      setFeedback({ kind: "success", text: "CRM tag created." });
    } catch (error) {
      setFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Unable to create tag.").summary,
      });
    }
  }

  async function handleDeleteTag(tagId: string, name: string) {
    setFeedback(null);
    try {
      await deleteTagMutation.mutateAsync(tagId);
      setFeedback({ kind: "success", text: `Deleted tag "${name}".` });
    } catch (error) {
      setFeedback({
        kind: "error",
        text: parseCrmApiError(error, "Unable to delete tag.").summary,
      });
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="CRM Sources & Tags"
        description="Configure tenant acquisition channels and shared CRM classification tags."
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

      {!canReadLists ? (
        <div className="crm-alert-warning text-sm" role="status">
          Listing existing sources and tags requires <code className="font-mono">crm:leads:read</code>.
          Creation actions remain available below.
        </div>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-2">
        {canManageSources ? (
          <section className="crm-surface space-y-4" aria-label="Lead Sources Management">
            <h2 className="text-base font-semibold">Lead Sources</h2>

            <form onSubmit={handleCreateSource} className="grid gap-3 sm:grid-cols-3">
              <div className="space-y-1">
                <Label htmlFor="sourceName">Name *</Label>
                <Input
                  id="sourceName"
                  placeholder="Partner Referral"
                  value={sourceName}
                  onChange={(e) => setSourceName(e.target.value)}
                  required
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="sourceCode">Code *</Label>
                <Input
                  id="sourceCode"
                  placeholder="partner-referral"
                  pattern="^[a-z0-9][a-z0-9_-]*$"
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

            {canReadLists ? (
              <div className="space-y-2 border-t pt-3">
                {sourcesQuery.isLoading ? (
                  <p className="text-sm text-muted-foreground">Loading lead sources...</p>
                ) : (sourcesQuery.data ?? []).length === 0 ? (
                  <p className="text-sm text-muted-foreground">No lead sources defined.</p>
                ) : (
                  <ul className="space-y-2">
                    {(sourcesQuery.data ?? []).map((source) => (
                      <li
                        key={source.id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-md border px-3 py-2 text-sm"
                      >
                        <div>
                          <p className="font-medium">{source.name}</p>
                          <p className="font-mono text-xs text-muted-foreground">
                            {source.code}
                          </p>
                        </div>
                        <div className="flex items-center gap-2">
                          <CrmStatusBadge
                            status={source.is_active ? "active" : "inactive"}
                            context="Lead source"
                          />
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() =>
                              void handleToggleSource(source.id, source.is_active)
                            }
                          >
                            {source.is_active ? "Deactivate" : "Activate"}
                          </Button>
                          <Button
                            type="button"
                            variant="destructive"
                            size="sm"
                            aria-label={`Delete source ${source.name}`}
                            onClick={() => void handleDeleteSource(source.id, source.name)}
                          >
                            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                          </Button>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ) : null}
          </section>
        ) : null}

        {canManageTags ? (
          <section className="crm-surface space-y-4" aria-label="CRM Tags Management">
            <h2 className="text-base font-semibold">CRM Tags</h2>

            <form onSubmit={handleCreateTag} className="grid gap-3 sm:grid-cols-3">
              <div className="space-y-1">
                <Label htmlFor="tagName">Tag Name *</Label>
                <Input
                  id="tagName"
                  placeholder="Enterprise"
                  value={tagName}
                  onChange={(e) => setTagName(e.target.value)}
                  required
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="tagColor">Color</Label>
                <select
                  id="tagColor"
                  value={tagColor}
                  onChange={(e) => setTagColor(e.target.value)}
                  className="crm-focus-ring flex h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                >
                  {TAG_COLOR_OPTIONS.map((color) => (
                    <option key={color} value={color}>
                      {color}
                    </option>
                  ))}
                </select>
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

            {canReadLists ? (
              <div className="space-y-2 border-t pt-3">
                {tagsQuery.isLoading ? (
                  <p className="text-sm text-muted-foreground">Loading tags...</p>
                ) : (tagsQuery.data ?? []).length === 0 ? (
                  <p className="text-sm text-muted-foreground">No CRM tags created yet.</p>
                ) : (
                  <ul className="space-y-2">
                    {(tagsQuery.data ?? []).map((tag) => (
                      <li
                        key={tag.id}
                        className="flex items-center justify-between gap-2 rounded-md border px-3 py-2 text-sm"
                      >
                        <CrmTagChip tag={tag} />
                        <Button
                          type="button"
                          variant="destructive"
                          size="sm"
                          aria-label={`Delete tag ${tag.name}`}
                          onClick={() => void handleDeleteTag(tag.id, tag.name)}
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </Button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ) : null}
          </section>
        ) : null}
      </div>
    </div>
  );
}
