"use client";

import { Pencil, Plus, Trash2, Warehouse as WarehouseIcon } from "lucide-react";
import { useState, type FormEvent } from "react";

import {
  formatWarehouseAddress,
  INVENTORY_PERMS,
  InventoryFeedback,
  parseWarehouseAddressInput,
} from "@/components/inventory/inventory-helpers";
import { InventoryRouteGuard } from "@/components/inventory/inventory-route-guard";
import { PageHeader } from "@/components/layout/page-header";
import { useIdempotencyIntent } from "@/components/sales/sales-helpers";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Pagination } from "@/components/ui/pagination";
import { SearchField } from "@/components/ui/search-field";
import { Select } from "@/components/ui/select";
import { useAuth } from "@/hooks/use-auth";
import {
  useCreateWarehouse,
  useDeleteWarehouse,
  useUpdateWarehouse,
  useWarehouses,
} from "@/hooks/use-inventory";
import { parseSalesFormError } from "@/services/sales";
import { toast } from "@/stores/toast-store";
import type { Warehouse } from "@/types/inventory";

const PAGE_LIMIT = 20;

export default function InventoryWarehousesPage() {
  return (
    <InventoryRouteGuard
      permission={INVENTORY_PERMS.WAREHOUSES_READ}
      title="Inventory — Warehouses"
    >
      <WarehousesContent />
    </InventoryRouteGuard>
  );
}

function WarehousesContent() {
  const { hasPermission } = useAuth();
  const canManage = hasPermission(INVENTORY_PERMS.WAREHOUSES_MANAGE);

  const [search, setSearch] = useState("");
  const [activeFilter, setActiveFilter] = useState<"all" | "active" | "inactive">("all");
  const [offset, setOffset] = useState(0);
  const [pageError, setPageError] = useState<unknown>(null);

  // Create/Edit modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Warehouse | null>(null);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [address, setAddress] = useState("");
  const [isDefault, setIsDefault] = useState(false);
  const [isActive, setIsActive] = useState(true);
  const [modalError, setModalError] = useState<unknown>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const createKey = useIdempotencyIntent();

  // Delete confirm state
  const [deleting, setDeleting] = useState<Warehouse | null>(null);

  const warehousesQuery = useWarehouses({
    q: search.trim() || undefined,
    is_active:
      activeFilter === "all" ? undefined : activeFilter === "active",
    limit: PAGE_LIMIT,
    offset,
  });

  const createMutation = useCreateWarehouse();
  const updateMutation = useUpdateWarehouse(editing?.id ?? "");
  const deleteMutation = useDeleteWarehouse();

  const items = warehousesQuery.data?.items ?? [];
  const total = warehousesQuery.data?.meta.total ?? 0;

  function closeModal() {
    setModalOpen(false);
    setEditing(null);
    setCode("");
    setName("");
    setAddress("");
    setIsDefault(false);
    setIsActive(true);
    setModalError(null);
    setFieldErrors({});
  }

  function openCreate() {
    closeModal();
    createKey.resetKey();
    setModalOpen(true);
  }

  function openEdit(wh: Warehouse) {
    setEditing(wh);
    setCode(wh.code);
    setName(wh.name);
    setAddress(formatWarehouseAddress(wh.address));
    setIsDefault(wh.is_default);
    setIsActive(wh.is_active);
    setModalError(null);
    setFieldErrors({});
    setModalOpen(true);
  }

  async function handleReloadAfterConflict() {
    setPageError(null);
    closeModal();
    await warehousesQuery.refetch();
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setModalError(null);
    setFieldErrors({});

    try {
      if (editing) {
        const updated = await updateMutation.mutateAsync({
          expected_version: editing.version,
          code: code.trim(),
          name: name.trim(),
          address: parseWarehouseAddressInput(address),
          is_default: isDefault,
          is_active: isActive,
        });
        toast({ title: `Updated warehouse ${updated.code}.`, variant: "success" });
        closeModal();
      } else {
        const created = await createKey.runOnce((key) =>
          createMutation.mutateAsync({
            payload: {
              code: code.trim(),
              name: name.trim(),
              address: parseWarehouseAddressInput(address),
              is_default: isDefault,
              is_active: isActive,
            },
            idempotencyKey: key,
          })
        );
        if (!created) return;
        toast({ title: `Created warehouse ${created.code}.`, variant: "success" });
        closeModal();
      }
    } catch (err) {
      setModalError(err);
      setFieldErrors(parseSalesFormError(err).fieldErrors);
    }
  }

  async function handleDelete() {
    if (!deleting) return;
    setPageError(null);
    try {
      await deleteMutation.mutateAsync(deleting.id);
      toast({ title: `Deleted warehouse ${deleting.code}.`, variant: "success" });
      setDeleting(null);
    } catch (err) {
      setDeleting(null);
      setPageError(err);
    }
  }

  const columns: DataTableColumn<Warehouse>[] = [
    {
      key: "code",
      header: "Code",
      cell: (row) => (
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-xs font-medium text-foreground">
            {row.code}
          </span>
          {row.is_default ? <Badge variant="success">Default</Badge> : null}
        </div>
      ),
    },
    {
      key: "name",
      header: "Name",
      cell: (row) => <span className="font-medium text-foreground">{row.name}</span>,
    },
    {
      key: "address",
      header: "Address",
      cell: (row) => (
        <span className="text-muted-foreground">
          {formatWarehouseAddress(row.address) || "—"}
        </span>
      ),
    },
    {
      key: "status",
      header: "Status",
      cell: (row) => (
        <Badge variant={row.is_active ? "success" : "secondary"}>
          {row.is_active ? "Active" : "Inactive"}
        </Badge>
      ),
    },
  ];

  if (canManage) {
    columns.push({
      key: "actions",
      header: "Actions",
      align: "right",
      cell: (row) => (
        <div className="inline-flex flex-wrap items-center justify-end gap-1.5">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => openEdit(row)}
          >
            <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Edit</span>
          </Button>
          {!row.is_default ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => setDeleting(row)}
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Delete</span>
            </Button>
          ) : null}
        </div>
      ),
    });
  }

  return (
    <div className="min-w-0 space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Overview", href: "/dashboard" },
              { label: "Stock Balances", href: "/inventory" },
              { label: "Warehouses" },
            ]}
          />
        }
        title="Warehouses"
        description="Storage locations and the default fulfillment warehouse for confirmed orders."
        actions={
          canManage ? (
            <Button type="button" onClick={openCreate}>
              <Plus className="h-4 w-4" aria-hidden="true" />
              <span>New Warehouse</span>
            </Button>
          ) : undefined
        }
      />

      <InventoryFeedback
        error={pageError}
        onReload={() => void handleReloadAfterConflict()}
      />

      <FilterToolbar label="Warehouse filters">
        <div className="min-w-0 flex-1 basis-56">
          <Label htmlFor="warehouse-search" className="sr-only">
            Search warehouses
          </Label>
          <SearchField
            id="warehouse-search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setOffset(0);
            }}
            onClear={() => {
              setSearch("");
              setOffset(0);
            }}
            placeholder="Search warehouse code or name..."
          />
        </div>
        <div className="w-full sm:w-44">
          <Label htmlFor="warehouse-active-filter" className="sr-only">
            Status
          </Label>
          <Select
            id="warehouse-active-filter"
            value={activeFilter}
            onChange={(e) => {
              setActiveFilter(e.target.value as "all" | "active" | "inactive");
              setOffset(0);
            }}
          >
            <option value="all">All statuses</option>
            <option value="active">Active</option>
            <option value="inactive">Inactive</option>
          </Select>
        </div>
      </FilterToolbar>

      {warehousesQuery.isError ? (
        <ErrorState
          title="Unable to load warehouses"
          message={parseSalesFormError(warehousesQuery.error, "Failed to load warehouses.").summary}
          onRetry={() => void warehousesQuery.refetch()}
        />
      ) : (
        <DataTable
          ariaLabel="Warehouses"
          columns={columns}
          rows={items}
          rowKey={(row) => row.id}
          loading={warehousesQuery.isLoading}
          emptyState={
            <EmptyState
              title="No warehouses found"
              description="Add a warehouse to start tracking inventory locations."
              icon={<WarehouseIcon className="h-5 w-5" />}
            />
          }
          footer={
            total > 0 ? (
              <Pagination
                total={total}
                offset={offset}
                limit={PAGE_LIMIT}
                visibleCount={items.length}
                itemLabel="warehouses"
                onOffsetChange={setOffset}
              />
            ) : undefined
          }
        />
      )}

      <Modal
        open={modalOpen}
        onClose={closeModal}
        title={editing ? `Edit warehouse ${editing.code}` : "Create warehouse"}
        description="Warehouse codes must be unique per organization."
      >
        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
          <InventoryFeedback
            error={modalError}
            onReload={() => void handleReloadAfterConflict()}
          />

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="wh-code">Code</Label>
              <Input
                id="wh-code"
                value={code}
                onChange={(e) => setCode(e.target.value.toUpperCase())}
                maxLength={32}
                required
                placeholder="MAIN"
                aria-invalid={Boolean(fieldErrors.code)}
              />
              {fieldErrors.code ? (
                <p className="text-xs text-destructive">{fieldErrors.code}</p>
              ) : null}
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="wh-name">Name</Label>
              <Input
                id="wh-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                maxLength={120}
                required
                placeholder="Main Warehouse"
                aria-invalid={Boolean(fieldErrors.name)}
              />
              {fieldErrors.name ? (
                <p className="text-xs text-destructive">{fieldErrors.name}</p>
              ) : null}
            </div>

            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="wh-address">Address</Label>
              <Input
                id="wh-address"
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                maxLength={255}
                placeholder="Building A, Industrial Park"
              />
            </div>

            <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 text-sm text-foreground sm:min-h-0">
              <input
                type="checkbox"
                checked={isDefault}
                onChange={(e) => setIsDefault(e.target.checked)}
                className="h-4 w-4 accent-primary"
              />
              <span>Default warehouse</span>
            </label>

            <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 text-sm text-foreground sm:min-h-0">
              <input
                type="checkbox"
                checked={isActive}
                onChange={(e) => setIsActive(e.target.checked)}
                className="h-4 w-4 accent-primary"
              />
              <span>Active</span>
            </label>
          </div>

          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" onClick={closeModal}>
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={createMutation.isPending || updateMutation.isPending}
            >
              {editing ? "Save changes" : "Create warehouse"}
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(deleting)}
        onClose={() => setDeleting(null)}
        onConfirm={() => void handleDelete()}
        title="Delete warehouse"
        description={
          deleting
            ? `Delete warehouse ${deleting.code} (${deleting.name})? Warehouses with existing stock or ledger entries cannot be deleted.`
            : ""
        }
        confirmLabel="Delete warehouse"
        variant="danger"
        loading={deleteMutation.isPending}
      />
    </div>
  );
}
