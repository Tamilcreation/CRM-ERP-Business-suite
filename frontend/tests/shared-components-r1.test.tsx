import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { DateInput } from "@/components/ui/date-input";
import { DropdownMenu } from "@/components/ui/dropdown-menu";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterToolbar } from "@/components/ui/filter-toolbar";
import { Input } from "@/components/ui/input";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { Pagination } from "@/components/ui/pagination";
import { SearchField } from "@/components/ui/search-field";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Toaster } from "@/components/ui/toast";
import { toast, useToastStore } from "@/stores/toast-store";

describe("R1 shared design system components", () => {
  afterEach(() => {
    act(() => {
      useToastStore.getState().clearToasts();
    });
  });

  it("renders Button variants and icon sizing cleanly", () => {
    render(
      <div>
        <Button variant="primary">Primary Action</Button>
        <Button variant="secondary">Secondary Action</Button>
        <Button variant="ghost">Ghost Action</Button>
        <Button variant="danger">Danger Action</Button>
        <Button variant="outline" size="icon" aria-label="Icon Action">
          +
        </Button>
      </div>
    );

    expect(screen.getByRole("button", { name: "Primary Action" })).toHaveClass("bg-primary");
    expect(screen.getByRole("button", { name: "Secondary Action" })).toHaveClass("bg-secondary");
    expect(screen.getByRole("button", { name: "Ghost Action" })).toHaveClass("hover:bg-surface-subtle");
    expect(screen.getByRole("button", { name: "Danger Action" })).toHaveClass("bg-destructive");
    expect(screen.getByRole("button", { name: "Icon Action" })).toHaveClass("w-11");
  });

  it("updates SegmentedControl active option and aria-pressed state", () => {
    function Demo() {
      const [view, setView] = useState<"board" | "list">("board");
      return (
        <SegmentedControl
          label="View mode"
          value={view}
          onValueChange={setView}
          options={[
            { value: "board", label: "Board" },
            { value: "list", label: "List" },
          ]}
        />
      );
    }

    render(<Demo />);
    const group = screen.getByRole("group", { name: "View mode" });
    const boardBtn = screen.getByRole("button", { name: "Board" });
    const listBtn = screen.getByRole("button", { name: "List" });

    expect(group).toBeInTheDocument();
    expect(boardBtn).toHaveAttribute("aria-pressed", "true");
    expect(listBtn).toHaveAttribute("aria-pressed", "false");

    fireEvent.click(listBtn);
    expect(boardBtn).toHaveAttribute("aria-pressed", "false");
    expect(listBtn).toHaveAttribute("aria-pressed", "true");
  });

  it("traps focus inside Modal, closes on Escape, and restores focus to trigger", async () => {
    function Demo() {
      const [open, setOpen] = useState(false);
      return (
        <div>
          <Button type="button" onClick={() => setOpen(true)}>
            Open Dialog
          </Button>
          <Modal
            open={open}
            onClose={() => setOpen(false)}
            title="Inspect Record"
            footer={
              <Button type="button" onClick={() => setOpen(false)}>
                Save
              </Button>
            }
          >
            <Input aria-label="Record Name" />
          </Modal>
        </div>
      );
    }

    render(<Demo />);
    const trigger = screen.getByRole("button", { name: "Open Dialog" });
    trigger.focus();
    fireEvent.click(trigger);

    const dialog = screen.getByRole("dialog", { name: "Inspect Record" });
    expect(dialog).toHaveAttribute("aria-modal", "true");

    const closeBtn = screen.getByRole("button", { name: "Close dialog" });
    const saveBtn = screen.getByRole("button", { name: "Save" });
    expect(closeBtn).toHaveFocus();

    saveBtn.focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(closeBtn).toHaveFocus();

    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(saveBtn).toHaveFocus();

    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(trigger).toHaveFocus();
  });

  it("renders ConfirmDialog and triggers confirm and cancel handlers", () => {
    const onConfirm = jest.fn();
    const onClose = jest.fn();

    render(
      <ConfirmDialog
        open
        onClose={onClose}
        onConfirm={onConfirm}
        title="Delete record"
        description="This action cannot be undone."
        confirmLabel="Delete"
        variant="danger"
      />
    );

    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("supports keyboard navigation and Escape closure on DropdownMenu", async () => {
    const onFirst = jest.fn();
    const onSecond = jest.fn();

    render(
      <DropdownMenu
        triggerLabel="Row actions"
        trigger={<span>Actions</span>}
        items={[
          { id: "edit", label: "Edit row", onSelect: onFirst },
          { id: "disabled", label: "Disabled row", disabled: true },
          { id: "archive", label: "Archive row", danger: true, onSelect: onSecond },
        ]}
      />
    );

    const trigger = screen.getByRole("button", { name: "Row actions" });
    trigger.focus();
    fireEvent.keyDown(trigger, { key: "ArrowDown" });

    const menu = screen.getByRole("menu", { name: "Row actions" });
    const editItem = screen.getByRole("menuitem", { name: "Edit row" });
    const archiveItem = screen.getByRole("menuitem", { name: "Archive row" });

    await waitFor(() => expect(editItem).toHaveFocus());

    fireEvent.keyDown(menu, { key: "ArrowDown" });
    await waitFor(() => expect(archiveItem).toHaveFocus());

    fireEvent.keyDown(menu, { key: "Home" });
    await waitFor(() => expect(editItem).toHaveFocus());

    fireEvent.keyDown(menu, { key: "End" });
    await waitFor(() => expect(archiveItem).toHaveFocus());

    fireEvent.keyDown(menu, { key: "Escape" });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();

    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("menuitem", { name: "Archive row" }));
    expect(onSecond).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("enqueues and dismisses Toast notifications across variants", () => {
    render(<Toaster />);

    act(() => {
      toast({
        title: "Pipeline saved",
        description: "All stage changes are live.",
        variant: "success",
      });
      toast({
        title: "Sync failed",
        variant: "danger",
      });
    });

    expect(screen.getByRole("status")).toHaveTextContent("Pipeline saved");
    expect(screen.getByRole("alert")).toHaveTextContent("Sync failed");

    fireEvent.click(screen.getByRole("button", { name: "Dismiss notification: Pipeline saved" }));
    expect(screen.queryByText("Pipeline saved")).not.toBeInTheDocument();
    expect(screen.getByText("Sync failed")).toBeInTheDocument();
  });

  it("renders inputs, data table, pagination, breadcrumbs, and state primitives cleanly", () => {
    const onClear = jest.fn();
    const onOffsetChange = jest.fn();
    const onRetry = jest.fn();

    render(
      <div>
        <Breadcrumbs items={[{ label: "CRM", href: "/crm/leads" }, { label: "Leads" }]} />
        <FilterToolbar>
          <SearchField aria-label="Filter items" value="acme" onChange={() => {}} onClear={onClear} />
          <Select aria-label="Select option" defaultValue="open">
            <option value="open">Open</option>
          </Select>
          <DateInput aria-label="Target date" defaultValue="2026-12-12" />
        </FilterToolbar>
        <Badge variant="teal">Teal Tag</Badge>
        <DataTable
          ariaLabel="Sample Records"
          columns={[
            { key: "name", header: "Name", cell: (r: { id: string; name: string }) => r.name },
          ]}
          rows={[{ id: "1", name: "Acme Corp" }]}
          rowKey={(r) => r.id}
          footer={
            <Pagination
              total={12}
              offset={0}
              limit={10}
              visibleCount={1}
              itemLabel="records"
              onOffsetChange={onOffsetChange}
            />
          }
        />
        <EmptyState title="Nothing queued" description="Everything is caught up." />
        <Skeleton className="h-4 w-24" />
        <ErrorState message="Temporary network glitch" onRetry={onRetry} />
      </div>
    );

    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toBeInTheDocument();
    expect(screen.getByText("Leads")).toHaveAttribute("aria-current", "page");
    fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(onClear).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("table", { name: "Sample Records" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(onOffsetChange).toHaveBeenCalledWith(10);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});
