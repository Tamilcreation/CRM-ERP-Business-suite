"use client";

import { useState, type FormEvent } from "react";

import { SalesFeedback } from "@/components/sales/sales-helpers";
import { canReadCrmOwners } from "@/components/crm/work-display";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { useAuth } from "@/hooks/use-auth";
import { useCrmOwners } from "@/hooks/use-crm";
import { useBulkReassignSalesOwnership } from "@/hooks/use-sales";
import { toast } from "@/stores/toast-store";
import type { SalesOwnershipEntityType } from "@/types/sales";

export function SalesBulkReassignModal({
  open,
  onClose,
  entityType,
  entityIds,
  onSuccess,
}: {
  open: boolean;
  onClose: () => void;
  entityType: SalesOwnershipEntityType;
  entityIds: string[];
  onSuccess: () => void;
}) {
  const { hasPermission } = useAuth();
  const canListOwners = canReadCrmOwners(hasPermission);
  const ownersQuery = useCrmOwners(Boolean(open && canListOwners));
  const reassign = useBulkReassignSalesOwnership();

  const [targetOwnerId, setTargetOwnerId] = useState("");
  const [submitError, setSubmitError] = useState<unknown>(null);

  const label = entityType === "quotation" ? "quotations" : "sales orders";

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setSubmitError(null);
    try {
      const res = await reassign.mutateAsync({
        entity_type: entityType,
        entity_ids: entityIds,
        target_owner_membership_id: targetOwnerId.trim(),
      });
      toast({
        title: `Reassigned ${res.updated_count} ${label}.`,
        variant: "success",
      });
      onSuccess();
      onClose();
    } catch (err) {
      setSubmitError(err);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`Reassign ${entityIds.length} ${label}`}
      description="Only mutable records matching the new active organization member are updated."
      className="max-w-md"
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        {submitError ? <SalesFeedback error={submitError} /> : null}

        <div className="space-y-1.5">
          <Label htmlFor="bulk-reassign-owner">Target owner</Label>
          {canListOwners ? (
            <Select
              id="bulk-reassign-owner"
              value={targetOwnerId}
              onChange={(e) => setTargetOwnerId(e.target.value)}
              required
            >
              <option value="">Select active member…</option>
              {(ownersQuery.data ?? []).map((owner) => (
                <option key={owner.id} value={owner.id}>
                  {owner.display_name}
                </option>
              ))}
            </Select>
          ) : (
            <Input
              id="bulk-reassign-owner"
              value={targetOwnerId}
              onChange={(e) => setTargetOwnerId(e.target.value)}
              required
              placeholder="Target membership UUID"
            />
          )}
        </div>

        <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-3">
          <Button
            type="button"
            variant="outline"
            onClick={onClose}
            disabled={reassign.isPending}
          >
            Cancel
          </Button>
          <Button type="submit" disabled={reassign.isPending}>
            {reassign.isPending ? "Reassigning..." : "Reassign ownership"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
