import { apiRequest } from "@/services/api-client";
import type { PaginatedResponse } from "@/types/api";

export interface Stage {
  id: string;
  name: string;
  slug: string;
  position: number;
  probability_pct: number;
  is_closed: boolean;
  is_won: boolean;
  color: string;
}

export interface Pipeline {
  id: string;
  name: string;
  description: string | null;
  is_active: boolean;
  is_default: boolean;
  stages: Stage[];
}

export interface DealInput {
  title: string;
  pipeline_id?: string;
  stage_id?: string;
  account_id?: string | null;
  primary_contact_id?: string | null;
  owner_membership_id?: string | null;
  expected_close_date?: string | null;
  amount?: string;
  currency?: string;
}

export interface Deal extends DealInput {
  id: string;
  pipeline_id: string;
  stage_id: string;
  closed_at: string | null;
  win_loss_reason: string | null;
  version: number;
}

export interface DealColumn {
  stage: Stage;
  deals: Deal[];
  total_count: number;
  has_more: boolean;
  totals_by_currency: { currency: string; total_amount: string; deal_count: number }[];
}

export type DealFilters = Record<string, string | number | undefined>;

function search(filters: DealFilters) {
  return new URLSearchParams(Object.entries(filters).flatMap(([key, value]) =>
    value === undefined || value === "" ? [] : [[key, String(value)]] as [string, string][]
  )).toString();
}

export function listPipelines(activeOnly = false, signal?: AbortSignal) {
  return apiRequest<Pipeline[]>(`/crm/pipelines?active_only=${activeOnly}`, { signal });
}

export function listDeals(filters: DealFilters, signal?: AbortSignal) {
  return apiRequest<PaginatedResponse<Deal>>(`/crm/deals?${search(filters)}`, { signal });
}

export function getBoard(pipeline: string, filters: DealFilters, signal?: AbortSignal) {
  return apiRequest<{ pipeline: Pipeline; columns: DealColumn[] }>(
    `/crm/pipelines/${pipeline}/kanban?${search(filters)}`, { signal }
  );
}

export function exportDeals(filters: DealFilters) {
  return apiRequest<string>(`/crm/deals/export?${search(filters)}`, { responseType: "text" });
}

export function createDeal(body: DealInput, key: string) {
  return apiRequest<Deal>("/crm/deals", { method: "POST", body, headers: { "Idempotency-Key": key } });
}

