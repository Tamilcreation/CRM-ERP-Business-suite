"use client";

import Link from "next/link";
import {
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";

import { cn } from "@/lib/utils";

export interface DropdownMenuItem {
  id: string;
  label: string;
  icon?: ReactNode;
  href?: string;
  disabled?: boolean;
  danger?: boolean;
  onSelect?: () => void;
}

export interface DropdownMenuProps {
  triggerLabel: string;
  trigger: ReactNode;
  items: readonly DropdownMenuItem[];
  header?: ReactNode;
  align?: "left" | "right";
  className?: string;
  triggerClassName?: string;
}

export function DropdownMenu({
  triggerLabel,
  trigger,
  items,
  header,
  align = "right",
  className,
  triggerClassName,
}: DropdownMenuProps) {
  const [open, setOpen] = useState(false);
  const menuId = useId();
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;

    function handlePointerDown(event: MouseEvent) {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    }

    document.addEventListener("mousedown", handlePointerDown);
    return () => document.removeEventListener("mousedown", handlePointerDown);
  }, [open]);

  function getMenuItems(): HTMLElement[] {
    if (!menuRef.current) return [];
    return Array.from(
      menuRef.current.querySelectorAll<HTMLElement>(
        "[role='menuitem']:not([aria-disabled='true']):not([disabled])"
      )
    );
  }

  function focusAt(index: number) {
    requestAnimationFrame(() => {
      const elements = getMenuItems();
      if (elements.length === 0) return;
      const safeIndex = ((index % elements.length) + elements.length) % elements.length;
      elements[safeIndex]?.focus();
    });
  }

  function handleTriggerKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key === "ArrowDown" || event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      setOpen(true);
      focusAt(0);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setOpen(true);
      focusAt(items.length - 1);
    } else if (event.key === "Escape" && open) {
      event.preventDefault();
      setOpen(false);
    }
  }

  function handleMenuKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const elements = getMenuItems();
    const currentIndex = elements.indexOf(document.activeElement as HTMLElement);

    if (event.key === "ArrowDown") {
      event.preventDefault();
      focusAt(currentIndex + 1);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      focusAt(currentIndex - 1);
    } else if (event.key === "Home") {
      event.preventDefault();
      focusAt(0);
    } else if (event.key === "End") {
      event.preventDefault();
      focusAt(elements.length - 1);
    } else if (event.key === "Escape") {
      event.preventDefault();
      setOpen(false);
      triggerRef.current?.focus();
    } else if (event.key === "Tab") {
      setOpen(false);
    }
  }

  return (
    <div ref={rootRef} className={cn("relative inline-block text-left", className)}>
      <button
        ref={triggerRef}
        type="button"
        aria-label={triggerLabel}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => {
          const next = !open;
          setOpen(next);
          if (next) focusAt(0);
        }}
        onKeyDown={handleTriggerKeyDown}
        className={cn(
          "inline-flex min-h-[44px] items-center gap-2 rounded-md border border-border-strong bg-surface px-2.5 text-sm text-foreground transition-colors duration-150 hover:bg-surface-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:h-9 sm:min-h-0",
          triggerClassName
        )}
      >
        {trigger}
      </button>

      {open ? (
        <div
          ref={menuRef}
          id={menuId}
          role="menu"
          aria-label={triggerLabel}
          onKeyDown={handleMenuKeyDown}
          className={cn(
            "overlay-glass absolute z-50 mt-1.5 min-w-[13rem] max-w-[18rem] rounded-lg border border-border p-1 shadow-raised focus:outline-none",
            align === "right" ? "right-0" : "left-0"
          )}
        >
          {header ? (
            <div className="border-b border-border px-2.5 py-2">{header}</div>
          ) : null}
          <div className="space-y-0.5 py-1">
            {items.map((item) => {
              const itemClasses = cn(
                "flex min-h-[44px] w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-sm transition-colors duration-150 focus-visible:bg-surface-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:min-h-[34px]",
                item.danger
                  ? "text-danger hover:bg-danger-subtle"
                  : "text-foreground hover:bg-surface-hover",
                item.disabled ? "pointer-events-none opacity-50" : undefined
              );

              if (item.href && !item.disabled) {
                return (
                  <Link
                    key={item.id}
                    href={item.href}
                    role="menuitem"
                    onClick={() => setOpen(false)}
                    className={itemClasses}
                  >
                    {item.icon}
                    <span className="truncate">{item.label}</span>
                  </Link>
                );
              }

              return (
                <button
                  key={item.id}
                  type="button"
                  role="menuitem"
                  disabled={item.disabled}
                  onClick={() => {
                    setOpen(false);
                    item.onSelect?.();
                  }}
                  className={itemClasses}
                >
                  {item.icon}
                  <span className="truncate">{item.label}</span>
                </button>
              );
            })}
          </div>
        </div>
      ) : null}
    </div>
  );
}
