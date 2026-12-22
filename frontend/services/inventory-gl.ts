import { apiRequest } from "@/services/api-client";
import { buildQueryString, idempotencyHeaders } from "@/services/sales";
import type {
  InventoryGlActivateRequest, InventoryGlActivateResultRead,
  InventoryGlCutoverPreviewRead, InventoryControlReconciliationRead,
} from "@/types/inventory-gl";

export const INVENTORY_GL_READ = "finance:inventory_gl:read";
export const INVENTORY_GL_MANAGE = "finance:inventory_gl:manage";

export function getCutoverPreview(tenantId: string, signal?: AbortSignal) {
  return apiRequest<InventoryGlCutoverPreviewRead>("/finance/inventory-gl/cutover-preview", { signal, tenantId });
}
export function activateInventoryGl(tenantId: string, payload: InventoryGlActivateRequest, key: string) {
  return apiRequest<InventoryGlActivateResultRead>("/finance/inventory-gl/activate", {
    method: "POST", tenantId, body: payload, headers: idempotencyHeaders(key),
  });
}
export function getInventoryControl(tenantId: string, asOfDate: string, signal?: AbortSignal) {
  return apiRequest<InventoryControlReconciliationRead>(
    "/finance/reconciliation/inventory-control" + buildQueryString({ as_of_date: asOfDate }), { signal, tenantId },
  );
}
