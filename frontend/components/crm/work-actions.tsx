"use client";

import { useState } from "react";

import { WorkError } from "@/components/crm/work-display";
import { WorkEditor, workLabels, type EditorMode } from "@/components/crm/work-editor";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/modal";
import { useCrmWorkMutation } from "@/hooks/use-crm-work";
import { toast } from "@/stores/toast-store";
import type { CrmOwner } from "@/types/crm";
import type { CrmTask, ParentPayload, TimelineKind, TimelineRecord, WorkMutation } from "@/types/crm-work";

const completedMessage = { create: "added", update: "saved", delete: "deleted", complete: "completed", reopen: "reopened" } as const;

export function useWorkActions(tenantId: string, reload: () => void) {
  const [editor, setEditor] = useState<EditorMode | null>(null);
  const [deleting, setDeleting] = useState<TimelineRecord | null>(null);
  const request = useCrmWorkMutation();

  function openEditor(mode: EditorMode) {
    request.reset();
    setEditor(mode);
  }

  function requestDelete(entry: TimelineRecord) {
    request.reset();
    setDeleting(entry);
  }

  async function submit(mutation: WorkMutation) {
    try {
      await request.mutateAsync({ tenantId, mutation });
      setEditor(null);
      setDeleting(null);
      toast({ title: `${workLabels[mutation.kind]} ${completedMessage[mutation.action]}.`, variant: "success" });
    } catch {
      setDeleting(null);
    }
  }

  function closeEditor() {
    if (!request.isPending) {
      request.reset();
      setEditor(null);
    }
  }

  function reloadWork() {
    closeEditor();
    reload();
  }

  return {
    editor,
    deleting,
    submit,
    requestDelete,
    closeEditor,
    closeDelete: () => { if (!request.isPending) setDeleting(null); },
    reloadWork,
    pending: request.isPending,
    error: request.error,
    startCreate: (kind: TimelineKind) => openEditor({ action: "create", kind }),
    startEdit: (entry: TimelineRecord) => openEditor({ action: "update", entry }),
  };
}

export type WorkActions = ReturnType<typeof useWorkActions>;

export function WorkDialogs({
  actions, parent, owners, canAssign,
}: {
  actions: WorkActions;
  parent?: ParentPayload;
  owners: readonly CrmOwner[];
  canAssign: boolean;
}) {
  const { editor, deleting } = actions;
  return (
    <>
      {!editor && <WorkError error={actions.error} reload={actions.reloadWork} />}
      {editor && (
        <WorkEditor
          mode={editor}
          parent={parent}
          owners={owners}
          canAssign={canAssign}
          pending={actions.pending}
          error={actions.error}
          onSave={(mutation) => void actions.submit(mutation)}
          onClose={actions.closeEditor}
          onReload={actions.reloadWork}
        />
      )}
      {deleting && (
        <ConfirmDialog
          open
          onClose={actions.closeDelete}
          title={`Delete ${workLabels[deleting.kind]}`}
          description={`Delete this ${deleting.kind}?`}
          confirmLabel="Delete"
          variant="danger"
          loading={actions.pending}
          onConfirm={() => void actions.submit({ action: "delete", kind: deleting.kind, id: deleting.record.id })}
        />
      )}
    </>
  );
}

export function TaskRowActions({
  task, canUpdate, canDelete, actions,
}: {
  task: CrmTask;
  canUpdate: boolean;
  canDelete: boolean;
  actions: WorkActions;
}) {
  const open = task.status === "open" || task.status === "in_progress";
  const entry = { kind: "task", record: task } as const;
  const operation = open ? "complete" : "reopen";
  if (!canUpdate && !canDelete) return null;
  return (
    <div className="flex flex-wrap gap-1" role="group" aria-label={`Actions for ${task.title}`}>
      {canUpdate && (
        <Button type="button" size="sm" variant="outline" disabled={actions.pending}
          onClick={() => void actions.submit({ kind: "task", action: operation, id: task.id, version: task.version })}>
          {open ? "Complete" : "Reopen"}
        </Button>
      )}
      {canUpdate && open && (
        <Button type="button" size="sm" variant="ghost" disabled={actions.pending} onClick={() => actions.startEdit(entry)}>Edit</Button>
      )}
      {canDelete && (
        <Button type="button" size="sm" variant="ghost" disabled={actions.pending} onClick={() => actions.requestDelete(entry)}>Delete</Button>
      )}
    </div>
  );
}
