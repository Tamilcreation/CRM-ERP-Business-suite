"use client";

import { ExternalLink } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import {
  AGING_PERMS,
  AgingBucketBadge,
  formatAgingErrorMessage,
  formatAgingMoney,
} from "@/components/finance/aging-helpers";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Modal } from "@/components/ui/modal";
import { Pagination } from "@/components/ui/pagination";
import { Skeleton } from "@/components/ui/skeleton";
import { useAgingDetails } from "@/hooks/use-aging";
import { useAuth } from "@/hooks/use-auth";
import type {
  AgingBucket,
  AgingDomain,
  AgingPartySummaryRead,
} from "@/types/aging";

export interface AgingDrilldownDrawerProps {
  open: boolean;
  onClose: () => void;
  domain: AgingDomain;
  party: AgingPartySummaryRead | null;
  asOfDate: string | undefined;
  bucket: AgingBucket | undefined;
  overdueOnly: boolean;
  searchQuery: string | undefined;
}

const DETAIL_LIMIT = 50;

export function AgingDrilldownDrawer({
  open,
  onClose,
  domain,
  party,
  asOfDate,
  bucket,
  overdueOnly,
  searchQuery,
}: AgingDrilldownDrawerProps) {
  const { hasPermission } = useAuth();
  const [offset, setOffset] = useState(0);

  useEffect(() => {
    setOffset(0);
  }, [party?.party_id, domain, asOfDate, bucket, overdueOnly, searchQuery]);

  const canOpenDocument =
    domain === "ar"
      ? hasPermission(AGING_PERMS.INVOICES_READ)
      : hasPermission(AGING_PERMS.AP_BILLS_READ);

  const queryParams =
    domain === "ar"
      ? {
          as_of_date: asOfDate,
          customer_id: party?.party_id,
          bucket,
          overdue_only: overdueOnly || undefined,
          q: searchQuery || undefined,
          limit: DETAIL_LIMIT,
          offset,
        }
      : {
          as_of_date: asOfDate,
          supplier_id: party?.party_id,
          bucket,
          overdue_only: overdueOnly || undefined,
          q: searchQuery || undefined,
          limit: DETAIL_LIMIT,
          offset,
        };

  const detailQuery = useAgingDetails(
    domain,
    queryParams,
    Boolean(open && party)
  );
  const data = detailQuery.data;

  const docNoun = domain === "ar" ? "Invoices" : "Supplier Bills";

  return (
    <Modal
      open={open && Boolean(party)}
      onClose={onClose}
      title={party ? `${party.party_name} — Open ${docNoun}` : `Open ${docNoun}`}
      description={`Historical balances as of ${asOfDate ?? data?.as_of_date ?? "organization today"}${
        party?.party_code ? ` · ${party.party_code}` : ""
      }`}
      className="max-h-[90vh] max-w-5xl overflow-y-auto"
      footer={
        <Button
          type="button"
          variant="secondary"
          className="min-h-[44px] sm:min-h-0"
          onClick={onClose}
        >
          Close
        </Button>
      }
    >
      <div className="space-y-4">
        {canOpenDocument ? (
          <p className="rounded-md border border-border bg-surface-subtle px-3 py-2 text-xs text-muted-foreground">
            Document links open the current document record, not the historical
            as-of snapshot.
          </p>
        ) : null}

        {detailQuery.isLoading ? (
          <div className="space-y-2">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-16 w-full" />
          </div>
        ) : detailQuery.isError ? (
          <ErrorState
            message={
              formatAgingErrorMessage(
                detailQuery.error,
                `Failed to load open ${docNoun.toLowerCase()}.`
              ).detail
            }
            onRetry={() => void detailQuery.refetch()}
          />
        ) : !data || data.items.length === 0 ? (
          <EmptyState
            title={`No matching open ${docNoun.toLowerCase()}`}
            description="This party may only hold an unapplied advance, or no documents match the active bucket/search filters."
          />
        ) : (
          <>
            {/* Desktop table */}
            <div className="hidden overflow-x-auto rounded-md border border-border sm:block">
              <table className="w-full min-w-[820px] border-collapse text-xs">
                <thead className="sticky top-0 bg-surface-subtle font-medium text-muted-foreground">
                  <tr className="border-b border-border">
                    <th className="px-2.5 py-2 text-left">Document</th>
                    <th className="px-2.5 py-2 text-left">Date / Due</th>
                    <th className="px-2.5 py-2 text-right">Original</th>
                    <th className="px-2.5 py-2 text-right">Notes (Net)</th>
                    <th className="px-2.5 py-2 text-right">Applied</th>
                    <th className="px-2.5 py-2 text-right">Outstanding</th>
                    <th className="px-2.5 py-2 text-center">Overdue</th>
                    <th className="px-2.5 py-2 text-center">Bucket</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border bg-surface">
                  {data.items.map((doc) => {
                    const href =
                      domain === "ar"
                        ? `/finance/invoices/${doc.document_id}`
                        : `/finance/bills/${doc.document_id}`;
                    return (
                      <tr key={doc.document_id} className="hover:bg-surface-subtle/50">
                        <td className="px-2.5 py-2">
                          <div className="space-y-0.5">
                            {canOpenDocument ? (
                              <Link
                                href={href}
                                className="inline-flex items-center gap-1 font-mono font-medium text-primary hover:underline"
                              >
                                {doc.document_number ?? "Unnumbered"}
                                <ExternalLink
                                  className="h-3 w-3"
                                  aria-hidden="true"
                                />
                              </Link>
                            ) : (
                              <span className="font-mono font-medium text-foreground">
                                {doc.document_number ?? "Unnumbered"}
                              </span>
                            )}
                            {doc.external_reference ? (
                              <p className="font-mono text-[11px] text-muted-foreground">
                                Ref: {doc.external_reference}
                              </p>
                            ) : null}
                          </div>
                        </td>
                        <td className="px-2.5 py-2 font-mono tabular-nums">
                          <div>{doc.accounting_date}</div>
                          <div className="text-[11px] text-muted-foreground">
                            {doc.due_date ? (
                              `Due ${doc.due_date}`
                            ) : (
                              <Badge variant="secondary">No due date</Badge>
                            )}
                          </div>
                        </td>
                        <td className="px-2.5 py-2 text-right font-mono tabular-nums">
                          {formatAgingMoney(doc.original_amount, doc.currency)}
                        </td>
                        <td className="px-2.5 py-2 text-right font-mono tabular-nums">
                          {formatAgingMoney(
                            doc.net_note_adjustments,
                            doc.currency
                          )}
                        </td>
                        <td className="px-2.5 py-2 text-right font-mono tabular-nums">
                          {formatAgingMoney(
                            doc.net_applied_amount,
                            doc.currency
                          )}
                        </td>
                        <td className="px-2.5 py-2 text-right font-mono font-semibold tabular-nums">
                          {formatAgingMoney(
                            doc.outstanding_amount,
                            doc.currency
                          )}
                        </td>
                        <td className="px-2.5 py-2 text-center font-mono tabular-nums">
                          {doc.days_overdue === null ? "—" : `${doc.days_overdue}d`}
                        </td>
                        <td className="px-2.5 py-2 text-center">
                          <AgingBucketBadge bucket={doc.bucket} />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {/* Mobile cards */}
            <div className="space-y-2.5 sm:hidden">
              {data.items.map((doc) => {
                const href =
                  domain === "ar"
                    ? `/finance/invoices/${doc.document_id}`
                    : `/finance/bills/${doc.document_id}`;
                return (
                  <div
                    key={doc.document_id}
                    className="space-y-2 rounded-lg border border-border bg-surface p-3 text-xs"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 space-y-0.5">
                        {canOpenDocument ? (
                          <Link
                            href={href}
                            className="inline-flex min-h-[44px] items-center gap-1 font-mono font-medium text-primary hover:underline"
                          >
                            {doc.document_number ?? "Unnumbered"}
                            <ExternalLink
                              className="h-3.5 w-3.5"
                              aria-hidden="true"
                            />
                          </Link>
                        ) : (
                          <p className="font-mono font-medium text-foreground">
                            {doc.document_number ?? "Unnumbered"}
                          </p>
                        )}
                        {doc.external_reference ? (
                          <p className="font-mono text-muted-foreground">
                            Ref: {doc.external_reference}
                          </p>
                        ) : null}
                      </div>
                      <AgingBucketBadge bucket={doc.bucket} />
                    </div>
                    <dl className="grid grid-cols-2 gap-1.5">
                      <div>
                        <dt className="text-muted-foreground">Date</dt>
                        <dd className="font-mono tabular-nums">
                          {doc.accounting_date}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-muted-foreground">Due Date</dt>
                        <dd className="font-mono tabular-nums">
                          {doc.due_date ?? "Missing"}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-muted-foreground">Original</dt>
                        <dd className="font-mono tabular-nums">
                          {formatAgingMoney(doc.original_amount, doc.currency)}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-muted-foreground">Applied</dt>
                        <dd className="font-mono tabular-nums">
                          {formatAgingMoney(
                            doc.net_applied_amount,
                            doc.currency
                          )}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-muted-foreground">Notes (Net)</dt>
                        <dd className="font-mono tabular-nums">
                          {formatAgingMoney(
                            doc.net_note_adjustments,
                            doc.currency
                          )}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-muted-foreground">Outstanding</dt>
                        <dd className="font-mono font-semibold tabular-nums">
                          {formatAgingMoney(
                            doc.outstanding_amount,
                            doc.currency
                          )}
                        </dd>
                      </div>
                    </dl>
                  </div>
                );
              })}
            </div>

            <Pagination
              offset={offset}
              limit={DETAIL_LIMIT}
              total={data.total_documents}
              visibleCount={data.items.length}
              onOffsetChange={setOffset}
            />
          </>
        )}
      </div>
    </Modal>
  );
}
