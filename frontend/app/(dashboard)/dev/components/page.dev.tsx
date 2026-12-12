"use client";

import { Inbox, MoreHorizontal } from "lucide-react";
import { notFound } from "next/navigation";
import { useState } from "react";

import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { DataTable } from "@/components/ui/data-table";
import { DateInput } from "@/components/ui/date-input";
import { DropdownMenu } from "@/components/ui/dropdown-menu";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Pagination } from "@/components/ui/pagination";
import { SearchField } from "@/components/ui/search-field";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { toast } from "@/stores/toast-store";

export default function DevComponentPreviewPage() {
  if (process.env.NODE_ENV !== "development") {
    notFound();
  }
  return <DevComponentPreviewContent />;
}

function DevComponentPreviewContent() {
  const [view, setView] = useState<"board" | "list">("board");
  const [search, setSearch] = useState("");
  const [modalOpen, setModalOpen] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);

  return (
    <div className="space-y-6">
      <PageHeader
        title="R1 Design System Preview"
        description="Development-only showcase of tokens, typography, and shared UI primitives."
        breadcrumbs={<Breadcrumbs items={[{ label: "Overview", href: "/dashboard" }, { label: "Dev Preview" }]} />}
        actions={
          <Button variant="primary" onClick={() => toast({ title: "Toast triggered", variant: "success" })}>
            Trigger Toast
          </Button>
        }
      />

      <Card>
        <CardHeader>
          <CardTitle>Controls, Inputs & Badges</CardTitle>
          <CardDescription>Token-backed variants and 44 px mobile touch targets.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="primary">Primary</Button>
            <Button variant="secondary">Secondary</Button>
            <Button variant="outline">Outline</Button>
            <Button variant="ghost">Ghost</Button>
            <Button variant="danger">Danger</Button>
            <SegmentedControl
              label="Preview mode"
              value={view}
              onValueChange={setView}
              options={[
                { value: "board", label: "Board" },
                { value: "list", label: "List" },
              ]}
            />
            <DropdownMenu
              triggerLabel="Sample menu"
              trigger={<MoreHorizontal className="h-4 w-4" />}
              items={[
                { id: "modal", label: "Open modal", onSelect: () => setModalOpen(true) },
                { id: "confirm", label: "Confirm delete", danger: true, onSelect: () => setConfirmOpen(true) },
              ]}
            />
          </div>

          <div className="flex flex-wrap gap-2">
            <Badge variant="default">Indigo</Badge>
            <Badge variant="teal">Teal Accent</Badge>
            <Badge variant="success">Success</Badge>
            <Badge variant="warning">Warning</Badge>
            <Badge variant="danger">Danger</Badge>
            <Badge variant="outline">Outline</Badge>
          </div>

          <FilterToolbar>
            <div className="space-y-1">
              <Label htmlFor="preview-search">Search</Label>
              <SearchField
                id="preview-search"
                placeholder="Search workspace..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                onClear={() => setSearch("")}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="preview-select">Stage</Label>
              <Select id="preview-select" defaultValue="qualified">
                <option value="qualified">Qualified</option>
                <option value="proposal">Proposal</option>
              </Select>
            </div>
            <div className="space-y-1">
              <Label htmlFor="preview-date">Close Date</Label>
              <DateInput id="preview-date" defaultValue="2026-12-31" />
            </div>
            <div className="space-y-1">
              <Label htmlFor="preview-text">Text</Label>
              <Input id="preview-text" placeholder="Standard input" />
            </div>
          </FilterToolbar>
        </CardContent>
      </Card>

      <DataTable
        ariaLabel="Preview table"
        columns={[
          { key: "name", header: "Workspace Item", cell: (r: { id: string; name: string; kpi: string }) => r.name },
          { key: "kpi", header: "Value", align: "right", cell: (r: { id: string; name: string; kpi: string }) => <span className="tabular-nums font-medium">{r.kpi}</span> },
        ]}
        rows={[
          { id: "1", name: "Enterprise Suite License", kpi: "$24,500.00" },
          { id: "2", name: "Annual Implementation", kpi: "$8,000.00" },
        ]}
        rowKey={(r) => r.id}
        footer={
          <Pagination
            total={2}
            offset={0}
            limit={25}
            visibleCount={2}
            itemLabel="items"
            onOffsetChange={() => {}}
          />
        }
      />

      <div className="grid gap-4 md:grid-cols-2">
        <EmptyState
          title="No open tasks"
          description="Shared EmptyState primitive."
          icon={<Inbox className="h-5 w-5" />}
        />
        <div className="space-y-3">
          <ErrorState message="Shared ErrorState banner." onRetry={() => {}} />
          <Skeleton className="h-10 w-full" />
        </div>
      </div>

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title="Sample Modal">
        <p className="type-body text-muted-foreground">Subtle glass overlay with Escape & focus wrap.</p>
      </Modal>
      <ConfirmDialog
        open={confirmOpen}
        onClose={() => setConfirmOpen(false)}
        onConfirm={() => setConfirmOpen(false)}
        title="Confirm action"
        description="Proceed with sample confirmation?"
        variant="danger"
      />
    </div>
  );
}
