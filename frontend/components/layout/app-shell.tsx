"use client";

import {
  ArrowLeftRight,
  BookOpen,
  BookmarkCheck,
  Boxes,
  Briefcase,
  ChartColumn,
  Building2,
  CalendarDays,
  ChevronDown,
  ClipboardCheck,
  ClipboardList,
  Contact,
  FileMinus2,
  FileText,
  GitCompareArrows,
  Handshake,
  Landmark,
  Layers,
  LayoutDashboard,
  ListChecks,
  LogOut,
  Menu,
  Monitor,
  Moon,
  Package,
  PackageCheck,
  PanelLeftClose,
  PanelLeftOpen,
  Percent,
  Receipt,
  Scale,
  ScrollText,
  ShieldCheck,
  ShoppingBag,
  SlidersHorizontal,
  Sun,
  Target,
  Truck,
  UserCircle2,
  Users,
  Warehouse,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type ComponentType,
  type ReactNode,
} from "react";

import { useTheme } from "@/components/theme-provider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DropdownMenu, type DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { useAuth } from "@/hooks/use-auth";
import { REPORT_DOMAIN_READS, REPORT_READ } from "@/lib/crm-reports";
import type { ThemePreference } from "@/lib/theme";
import { cn } from "@/lib/utils";
import { useWorkspaceStore } from "@/stores/workspace-store";

interface NavItem {
  label: string;
  href: string;
  icon: ComponentType<{ className?: string }>;
  requiredPermission?: string;
  requiredAnyPermissions?: readonly string[];
  exact?: boolean;
}

interface NavSection {
  title: string;
  items: NavItem[];
}

const NAVIGATION_SECTIONS: NavSection[] = [
  {
    title: "Platform",
    items: [
      { label: "Overview", href: "/dashboard", icon: LayoutDashboard },
      { label: "Organizations", href: "/settings/organizations", icon: Building2 },
      {
        label: "Users & Invites",
        href: "/settings/users",
        icon: Users,
        requiredPermission: "users:membership:read",
      },
      {
        label: "Roles & RBAC",
        href: "/settings/roles",
        icon: ShieldCheck,
        requiredPermission: "rbac:role:read",
      },
      {
        label: "Audit Logs",
        href: "/settings/audit-logs",
        icon: ScrollText,
        requiredPermission: "audit:log:read",
      },
      { label: "Profile & Sessions", href: "/settings/profile", icon: UserCircle2 },
    ],
  },
  {
    title: "CRM",
    items: [
      {
        label: "Reports",
        href: "/crm",
        icon: ChartColumn,
        requiredPermission: REPORT_READ,
        requiredAnyPermissions: REPORT_DOMAIN_READS,
        exact: true,
      },
      {
        label: "Leads",
        href: "/crm/leads",
        icon: Target,
        requiredPermission: "crm:leads:read",
      },
      {
        label: "Contacts",
        href: "/crm/contacts",
        icon: Contact,
        requiredPermission: "crm:contacts:read",
      },
      {
        label: "Companies",
        href: "/crm/accounts",
        icon: Briefcase,
        requiredPermission: "crm:accounts:read",
      },
      {
        label: "Deals",
        href: "/crm/deals",
        icon: Handshake,
        requiredAnyPermissions: ["crm:deals:read", "crm:deals:read_all"],
      },
      {
        label: "Tasks",
        href: "/crm/tasks",
        icon: ListChecks,
        requiredPermission: "crm:tasks:read",
      },
      {
        label: "Pipelines",
        href: "/crm/settings/pipelines",
        icon: SlidersHorizontal,
        requiredPermission: "crm:pipelines:manage",
      },
      {
        label: "Sources & Tags",
        href: "/crm/settings",
        icon: SlidersHorizontal,
        requiredAnyPermissions: ["crm:lead_sources:manage", "crm:tags:manage"],
      },
    ],
  },
  {
    title: "Sales",
    items: [
      {
        label: "Products",
        href: "/sales/products",
        icon: Package,
        requiredPermission: "sales:products:read",
      },
      {
        label: "Price Books",
        href: "/sales/price-books",
        icon: BookOpen,
        requiredPermission: "sales:price_books:read",
      },
      {
        label: "Quotations",
        href: "/sales/quotations",
        icon: FileText,
        requiredAnyPermissions: ["sales:quotations:read", "sales:quotations:read_all"],
      },
      {
        label: "Sales Orders",
        href: "/sales/orders",
        icon: ClipboardCheck,
        requiredAnyPermissions: ["sales:orders:read", "sales:orders:read_all"],
      },
    ],
  },
  {
    title: "Inventory",
    items: [
      {
        label: "Stock Balances",
        href: "/inventory",
        icon: Boxes,
        requiredPermission: "inventory:stock:read",
        exact: true,
      },
      {
        label: "Warehouses",
        href: "/inventory/warehouses",
        icon: Warehouse,
        requiredPermission: "inventory:warehouses:read",
      },
      {
        label: "Stock Ledger",
        href: "/inventory/ledger",
        icon: ScrollText,
        requiredPermission: "inventory:stock:read",
      },
      {
        label: "Transfers",
        href: "/inventory/transfers",
        icon: ArrowLeftRight,
        requiredPermission: "inventory:transfers:read",
      },
      {
        label: "Reservations",
        href: "/inventory/reservations",
        icon: BookmarkCheck,
        requiredPermission: "inventory:reservations:read",
      },
    ],
  },
  {
    title: "Procurement",
    items: [
      {
        label: "Suppliers",
        href: "/procurement/suppliers",
        icon: Truck,
        requiredPermission: "procurement:suppliers:read",
      },
      {
        label: "Requisitions",
        href: "/procurement/requisitions",
        icon: ClipboardList,
        requiredPermission: "procurement:requisitions:read",
      },
      {
        label: "Purchase Orders",
        href: "/procurement/orders",
        icon: ShoppingBag,
        requiredPermission: "procurement:orders:read",
      },
      {
        label: "Goods Receipts",
        href: "/procurement/receipts",
        icon: PackageCheck,
        requiredPermission: "procurement:receipts:read",
      },
    ],
  },
  {
    title: "Finance",
    items: [
      {
        label: "Overview & Setup",
        href: "/finance",
        icon: Landmark,
        requiredAnyPermissions: [
          "finance:settings:read",
          "finance:accounts:read",
          "finance:periods:read",
          "finance:journals:read",
          "finance:reports:read",
          "finance:ap_bills:read",
          "finance:ap_notes:read",
          "finance:ap_reconciliation:read",
          "finance:ar_aging:read",
          "finance:ap_aging:read",
        ],
        exact: true,
      },
      {
        label: "Chart of Accounts",
        href: "/finance/coa",
        icon: BookOpen,
        requiredPermission: "finance:accounts:read",
      },
      {
        label: "Fiscal Periods",
        href: "/finance/periods",
        icon: CalendarDays,
        requiredPermission: "finance:periods:read",
      },
      {
        label: "Journal Entries",
        href: "/finance/journals",
        icon: ScrollText,
        requiredPermission: "finance:journals:read",
      },
      {
        label: "Financial Reports",
        href: "/finance/reports",
        icon: Scale,
        requiredPermission: "finance:reports:read",
      },
      {
        label: "Tax Rates",
        href: "/finance/taxes",
        icon: Percent,
        requiredPermission: "finance:taxes:read",
      },
      {
        label: "AR Invoices",
        href: "/finance/invoices",
        icon: Receipt,
        requiredPermission: "finance:invoices:read",
      },
      {
        label: "Credit & Debit Notes",
        href: "/finance/notes",
        icon: FileMinus2,
        requiredPermission: "finance:notes:read",
      },
      {
        label: "Customer Receipts",
        href: "/finance/receipts",
        icon: Receipt,
        requiredPermission: "finance:receipts:read",
      },
      {
        label: "Receipt Settings",
        href: "/finance/receipts/settings",
        icon: SlidersHorizontal,
        requiredPermission: "finance:receipts:manage_settings",
      },
      {
        label: "Supplier Bills",
        href: "/finance/bills",
        icon: Receipt,
        requiredPermission: "finance:ap_bills:read",
      },
      {
        label: "Supplier Payments",
        href: "/finance/supplier-payments",
        icon: Receipt,
        requiredPermission: "finance:supplier_payments:read",
      },
      {
        label: "Supplier Payment Settings",
        href: "/finance/supplier-payments/settings",
        icon: SlidersHorizontal,
        requiredPermission: "finance:supplier_payments:manage_settings",
      },
      {
        label: "AP Debit & Credit Notes",
        href: "/finance/ap-notes",
        icon: FileMinus2,
        requiredPermission: "finance:ap_notes:read",
      },
      {
        label: "Aging Reports",
        href: "/finance/aging",
        icon: ChartColumn,
        requiredAnyPermissions: [
          "finance:ar_aging:read",
          "finance:ap_aging:read",
        ],
      },
      {
        label: "Reconciliation",
        href: "/finance/reconciliation",
        icon: GitCompareArrows,
        requiredAnyPermissions: [
          "finance:reconciliation:read",
          "finance:inventory_gl:read",
          "finance:ap_reconciliation:read",
          "finance:receipts:read",
          "finance:supplier_payments:read",
        ],
      },
    ],
  },
];

function getInitials(nameOrEmail: string): string {
  const parts = nameOrEmail.trim().split(/[\s@._-]+/).filter(Boolean);
  if (parts.length === 0) return "U";
  if (parts.length === 1) return (parts[0] ?? "U").slice(0, 2).toUpperCase();
  return `${parts[0]?.[0] ?? ""}${parts[1]?.[0] ?? ""}`.toUpperCase();
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { sidebarCollapsed, hydrateSidebar, toggleSidebar } = useWorkspaceStore();
  const { theme, resolvedTheme, setTheme } = useTheme();
  const drawer = useRef<HTMLDialogElement>(null);
  const mainRef = useRef<HTMLElement>(null);
  const desktopNavRef = useRef<HTMLElement>(null);
  const scrollPositionsRef = useRef<Map<string, number>>(new Map());
  const isPopStateRef = useRef(false);
  const navClickedRef = useRef(false);
  const suppressScrollSaveRef = useRef(false);
  const prevRouteKeyRef = useRef<string>("");
  const [drawerOpen, setDrawerOpen] = useState(false);

  useEffect(() => {
    hydrateSidebar();
  }, [hydrateSidebar]);

  useEffect(() => {
    const desktop = window.matchMedia?.("(min-width: 768px)");
    const closeOnDesktop = () => {
      if (desktop?.matches && drawer.current?.open) drawer.current.close();
    };
    desktop?.addEventListener("change", closeOnDesktop);
    return () => desktop?.removeEventListener("change", closeOnDesktop);
  }, []);

  const {
    context,
    hasPermission,
    switchOrganization,
    isSwitchingOrganization,
    logout,
    isLoggingOut,
  } = useAuth();

  async function handleOrganizationChange(event: ChangeEvent<HTMLSelectElement>) {
    const targetOrgId = event.target.value;
    if (!targetOrgId) return;
    await switchOrganization(targetOrgId);
  }

  async function handleLogout() {
    await logout();
    router.replace("/login");
  }

  const organizations = context?.organizations ?? [];
  const activeOrgId = context?.active_organization?.id ?? "";
  const routeKey = `${activeOrgId}:${pathname}`;
  const activeOrgIdRef = useRef(activeOrgId);
  activeOrgIdRef.current = activeOrgId;

  useEffect(() => {
    const handlePopState = () => {
      isPopStateRef.current = true;
      navClickedRef.current = false;
      const main = mainRef.current;
      const popKey = `${activeOrgIdRef.current}:${window.location.pathname}`;
      const savedTop = scrollPositionsRef.current.get(popKey);
      if (main && savedTop !== undefined) {
        suppressScrollSaveRef.current = true;
        if (typeof window.requestAnimationFrame === "function") {
          window.requestAnimationFrame(() => {
            if (typeof main.scrollTo === "function") {
              main.scrollTo({ top: savedTop, behavior: "auto" });
            }
            main.scrollTop = savedTop;
            suppressScrollSaveRef.current = false;
          });
        } else {
          if (typeof main.scrollTo === "function") {
            main.scrollTo({ top: savedTop, behavior: "auto" });
          }
          main.scrollTop = savedTop;
          suppressScrollSaveRef.current = false;
        }
      }
    };
    window.addEventListener("popstate", handlePopState, true);
    return () => window.removeEventListener("popstate", handlePopState, true);
  }, []);

  useEffect(() => {
    const main = mainRef.current;
    const prevKey = prevRouteKeyRef.current;
    prevRouteKeyRef.current = routeKey;
    if (!main || !prevKey || prevKey === routeKey) {
      isPopStateRef.current = false;
      navClickedRef.current = false;
      suppressScrollSaveRef.current = false;
      return;
    }

    const restoringPopState = isPopStateRef.current && !navClickedRef.current;
    isPopStateRef.current = false;
    navClickedRef.current = false;

    const targetTop = restoringPopState
      ? (scrollPositionsRef.current.get(routeKey) ?? 0)
      : 0;

    const applyScroll = () => {
      if (typeof main.scrollTo === "function") {
        main.scrollTo({ top: targetTop, behavior: "auto" });
      }
      main.scrollTop = targetTop;
    };

    suppressScrollSaveRef.current = true;
    applyScroll();
    const rafId =
      typeof window.requestAnimationFrame === "function"
        ? window.requestAnimationFrame(() => {
            if (restoringPopState && main.scrollTop !== targetTop) {
              applyScroll();
            }
            suppressScrollSaveRef.current = false;
          })
        : null;
    if (rafId === null) {
      suppressScrollSaveRef.current = false;
    }
    return () => {
      if (rafId !== null && typeof window.cancelAnimationFrame === "function") {
        window.cancelAnimationFrame(rafId);
      }
    };
  }, [routeKey]);

  useEffect(() => {
    const nav = desktopNavRef.current;
    if (!nav) return;
    const activeLink = nav.querySelector<HTMLElement>('[aria-current="page"]');
    if (!activeLink || typeof activeLink.scrollIntoView !== "function") return;
    const navRect = nav.getBoundingClientRect();
    const linkRect = activeLink.getBoundingClientRect();
    if (
      navRect.height > 0 &&
      (linkRect.top < navRect.top || linkRect.bottom > navRect.bottom)
    ) {
      activeLink.scrollIntoView({ block: "nearest" });
    }
  }, [routeKey]);

  function handleMainScroll() {
    const main = mainRef.current;
    if (!main || suppressScrollSaveRef.current || prevRouteKeyRef.current !== routeKey) {
      return;
    }
    scrollPositionsRef.current.set(routeKey, main.scrollTop);
  }

  function handleNavClick(targetHref: string, closeDrawer?: () => void) {
    isPopStateRef.current = false;
    navClickedRef.current = true;
    closeDrawer?.();

    const main = mainRef.current;
    if (!main) return;
    if (pathname === targetHref) {
      if (typeof main.scrollTo === "function") {
        main.scrollTo({ top: 0, behavior: "auto" });
      }
      main.scrollTop = 0;
      scrollPositionsRef.current.set(routeKey, 0);
    } else {
      // Preserve the outgoing route's scroll offset before DOM swaps clamp scrollTop to 0.
      scrollPositionsRef.current.set(routeKey, main.scrollTop);
      suppressScrollSaveRef.current = true;
    }
  }
  const userDisplay = context?.user
    ? context.user.profile?.full_name ?? context.user.email
    : "Workspace User";

  const themeLabels: Record<ThemePreference, string> = {
    light: "Light",
    dark: "Dark",
    system: "System",
  };

  const themeItems: DropdownMenuItem[] = [
    {
      id: "theme-light",
      label: "Light",
      icon: <Sun className="h-4 w-4 text-muted-foreground" aria-hidden="true" />,
      onSelect: () => setTheme("light"),
    },
    {
      id: "theme-dark",
      label: "Dark",
      icon: <Moon className="h-4 w-4 text-muted-foreground" aria-hidden="true" />,
      onSelect: () => setTheme("dark"),
    },
    {
      id: "theme-system",
      label: "System",
      icon: <Monitor className="h-4 w-4 text-muted-foreground" aria-hidden="true" />,
      onSelect: () => setTheme("system"),
    },
  ];

  const userMenuItems: DropdownMenuItem[] = [
    {
      id: "profile",
      label: "Profile & Sessions",
      href: "/settings/profile",
      icon: <UserCircle2 className="h-4 w-4 text-muted-foreground" aria-hidden="true" />,
    },
    {
      id: "organizations",
      label: "Organizations",
      href: "/settings/organizations",
      icon: <Building2 className="h-4 w-4 text-muted-foreground" aria-hidden="true" />,
    },
  ];

  function navigation(
    collapsed: boolean,
    onNavigate?: () => void,
    isMobileDrawer = false
  ) {
    return (
      <nav
        ref={isMobileDrawer ? undefined : desktopNavRef}
        className="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-y-contain px-2.5 py-3"
        aria-label="Workspace Navigation"
      >
        {NAVIGATION_SECTIONS.map((section) => {
          const visibleItems = section.items.filter((item) => {
            if (item.requiredPermission && !hasPermission(item.requiredPermission)) {
              return false;
            }
            if (
              item.requiredAnyPermissions &&
              !item.requiredAnyPermissions.some((code) => hasPermission(code))
            ) {
              return false;
            }
            return true;
          });
          if (visibleItems.length === 0) {
            return null;
          }
          return (
            <div key={section.title} className="space-y-1">
              {!collapsed ? (
                <p className="px-2.5 pb-1 pt-1 text-[11px] font-semibold uppercase tracking-[0.08em] text-sidebar-muted">
                  {section.title}
                </p>
              ) : (
                <div className="mx-2 my-1 border-t border-sidebar-border" aria-hidden="true" />
              )}
              {visibleItems.map((item) => {
                const Icon = item.icon;
                const isActive =
                  pathname === item.href ||
                  (!item.exact && item.href !== "/dashboard" && pathname.startsWith(`${item.href}/`));
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={() => handleNavClick(item.href, onNavigate)}
                    title={collapsed ? item.label : undefined}
                    aria-label={collapsed ? item.label : undefined}
                    aria-current={isActive ? "page" : undefined}
                    className={cn(
                      "relative flex min-h-[44px] items-center gap-2.5 rounded-md px-2.5 py-2 text-sm transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sidebar-accent sm:min-h-0",
                      collapsed ? "justify-center px-0" : undefined,
                      isActive
                        ? "bg-sidebar-surface font-medium text-sidebar-foreground shadow-card before:absolute before:inset-y-1.5 before:left-0 before:w-0.5 before:rounded-full before:bg-sidebar-accent"
                        : "text-sidebar-muted hover:bg-sidebar-hover hover:text-sidebar-foreground"
                    )}
                  >
                    <Icon
                      className={cn(
                        "h-4 w-4 shrink-0",
                        isActive ? "text-sidebar-accent" : "text-sidebar-muted"
                      )}
                    />
                    {!collapsed ? <span className="truncate">{item.label}</span> : null}
                  </Link>
                );
              })}
            </div>
          );
        })}
      </nav>
    );
  }

  return (
    <div className="flex h-dvh overflow-hidden bg-background text-foreground">
      <aside
        aria-label="Primary Sidebar"
        className={cn(
          "chrome-sidebar hidden h-full min-h-0 shrink-0 flex-col border-r border-sidebar-border text-sidebar-foreground transition-[width] duration-150 md:flex",
          sidebarCollapsed ? "w-sidebar-collapsed" : "w-sidebar"
        )}
      >
        <div
          className={cn(
            "flex h-14 shrink-0 items-center border-b border-sidebar-border px-3",
            sidebarCollapsed ? "justify-center" : "justify-between"
          )}
        >
          {!sidebarCollapsed ? (
            <Link
              href="/dashboard"
              onClick={() => handleNavClick("/dashboard")}
              className="flex items-center gap-2 rounded-sm font-semibold tracking-tight text-sidebar-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sidebar-accent"
            >
              <span className="flex h-7 w-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
                <Layers className="h-4 w-4" aria-hidden="true" />
              </span>
              <span>Business Suite</span>
            </Link>
          ) : null}
          <Button
            type="button"
            variant="ghost"
            size="icon"
            onClick={toggleSidebar}
            aria-label="Toggle navigation sidebar"
            aria-expanded={!sidebarCollapsed}
            className="text-sidebar-muted hover:bg-sidebar-hover hover:text-sidebar-foreground"
          >
            {sidebarCollapsed ? (
              <PanelLeftOpen className="h-4 w-4" aria-hidden="true" />
            ) : (
              <PanelLeftClose className="h-4 w-4" aria-hidden="true" />
            )}
          </Button>
        </div>

        {navigation(sidebarCollapsed)}
      </aside>

      <dialog
        ref={drawer}
        id="mobile-navigation"
        aria-label="Navigation sidebar"
        onClose={() => setDrawerOpen(false)}
        className="chrome-sidebar fixed inset-y-0 left-0 right-auto m-0 h-dvh max-h-none w-sidebar max-w-full flex-col border-r border-sidebar-border text-sidebar-foreground shadow-raised backdrop:[background-color:var(--glass-backdrop)] open:flex"
      >
        <div className="flex h-14 shrink-0 items-center justify-between border-b border-sidebar-border px-3">
          <Link
            href="/dashboard"
            className="flex items-center gap-2 font-semibold tracking-tight text-sidebar-foreground"
            onClick={() =>
              handleNavClick("/dashboard", () => drawer.current?.close())
            }
          >
            <span className="flex h-7 w-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
              <Layers className="h-4 w-4" aria-hidden="true" />
            </span>
            <span>Business Suite</span>
          </Link>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label="Close navigation sidebar"
            onClick={() => drawer.current?.close()}
            className="text-sidebar-muted hover:bg-sidebar-hover hover:text-sidebar-foreground"
          >
            <X className="h-4 w-4" />
          </Button>
        </div>
        {drawerOpen &&
          navigation(false, () => drawer.current?.close(), true)}
      </dialog>

      <div className="flex h-full min-h-0 min-w-0 flex-1 flex-col">
        <header className="chrome-header relative z-30 flex min-h-14 shrink-0 items-center justify-between gap-2 border-b border-border px-3 sm:px-6">
          <div className="flex min-w-0 flex-1 items-center gap-2 sm:gap-3">
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="shrink-0 md:hidden"
              aria-label="Open navigation sidebar"
              aria-controls="mobile-navigation"
              aria-expanded={drawerOpen}
              onClick={() => {
                drawer.current?.showModal();
                setDrawerOpen(true);
              }}
            >
              <Menu className="h-4 w-4" />
            </Button>
            {organizations.length > 0 ? (
              <label className="flex min-w-0 flex-1 items-center gap-2 text-xs text-muted-foreground sm:flex-initial">
                <span className="hidden shrink-0 font-medium text-muted-foreground sm:inline">
                  Organization:
                </span>
                <select
                  aria-label="Active Organization"
                  value={activeOrgId}
                  onChange={handleOrganizationChange}
                  disabled={isSwitchingOrganization}
                  className="h-11 w-full min-w-0 max-w-full truncate rounded-md border border-border-strong bg-surface px-2.5 text-sm text-foreground shadow-card transition-[border-color,box-shadow] duration-150 focus-visible:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:h-8 sm:w-auto sm:max-w-[16rem]"
                >
                  {!activeOrgId ? (
                    <option value="">Select organization...</option>
                  ) : null}
                  {organizations.map((org) => (
                    <option key={org.id} value={org.id}>
                      {org.name} ({org.status})
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <Badge variant="outline" className="min-w-0">
                <span className="truncate">No Organization Selected</span>
              </Badge>
            )}
          </div>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            <DropdownMenu
              triggerLabel="Theme"
              triggerClassName="h-11 w-11 justify-center px-0 border-border bg-surface hover:bg-surface-hover sm:h-8 sm:w-auto sm:px-2.5"
              trigger={
                <>
                  {theme === "dark" ? (
                    <Moon className="h-4 w-4 text-foreground" aria-hidden="true" />
                  ) : theme === "light" ? (
                    <Sun className="h-4 w-4 text-foreground" aria-hidden="true" />
                  ) : (
                    <Monitor className="h-4 w-4 text-foreground" aria-hidden="true" />
                  )}
                  <span className="hidden text-xs font-medium text-foreground sm:inline">
                    {themeLabels[theme]}
                  </span>
                </>
              }
              header={
                <p className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
                  Theme: {themeLabels[theme]}
                  {theme === "system" ? ` (${themeLabels[resolvedTheme]})` : ""}
                </p>
              }
              items={themeItems}
            />
            {context?.user ? (
              <DropdownMenu
                triggerLabel="Account menu"
                className="hidden sm:inline-block"
                triggerClassName="h-8 gap-2 border-border bg-surface px-2 hover:bg-surface-hover"
                trigger={
                  <>
                    <span
                      className="flex h-5 w-5 items-center justify-center rounded-full bg-primary/15 text-[10px] font-semibold text-primary"
                      aria-hidden="true"
                    >
                      {getInitials(userDisplay)}
                    </span>
                    <span className="max-w-36 truncate text-xs font-medium text-foreground">
                      {userDisplay}
                    </span>
                    <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
                  </>
                }
                header={
                  <div className="space-y-0.5">
                    <p className="truncate text-xs font-medium text-foreground">{userDisplay}</p>
                    <p className="truncate text-[11px] text-muted-foreground">
                      {context.user.email}
                    </p>
                  </div>
                }
                items={userMenuItems}
              />
            ) : null}
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="shrink-0"
              onClick={handleLogout}
              disabled={isLoggingOut}
            >
              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Sign Out</span>
            </Button>
          </div>
        </header>

        <main
          ref={mainRef}
          key={context?.active_organization?.id}
          onScroll={handleMainScroll}
          className="min-h-0 w-full min-w-0 flex-1 overflow-y-auto overscroll-y-contain p-3 sm:p-6"
        >
          <div className="mx-auto w-full max-w-content">
            {isSwitchingOrganization ? (
              <p role="status" className="type-body text-muted-foreground">
                Switching organization...
              </p>
            ) : (
              children
            )}
          </div>
        </main>
      </div>
    </div>
  );
}
