"use client";

import {
  Briefcase,
  Building2,
  ChevronDown,
  Contact,
  Handshake,
  Layers,
  LayoutDashboard,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  ScrollText,
  ShieldCheck,
  SlidersHorizontal,
  Target,
  UserCircle2,
  Users,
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

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DropdownMenu, type DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { useAuth } from "@/hooks/use-auth";
import { cn } from "@/lib/utils";
import { useWorkspaceStore } from "@/stores/workspace-store";

interface NavItem {
  label: string;
  href: string;
  icon: ComponentType<{ className?: string }>;
  requiredPermission?: string;
  requiredAnyPermissions?: readonly string[];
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
  const { sidebarCollapsed, toggleSidebar } = useWorkspaceStore();
  const drawer = useRef<HTMLDialogElement>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);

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
  const userDisplay = context?.user
    ? context.user.profile?.full_name ?? context.user.email
    : "Workspace User";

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

  function navigation(collapsed: boolean, onNavigate?: () => void) {
    return (
      <nav className="flex-1 space-y-4 overflow-y-auto px-2.5 py-3" aria-label="Workspace Navigation">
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
                  (item.href !== "/dashboard" && pathname.startsWith(`${item.href}/`));
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={onNavigate}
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
    <div className="flex min-h-screen bg-background text-foreground">
      <aside
        aria-label="Primary Sidebar"
        className={cn(
          "hidden shrink-0 flex-col border-r border-sidebar-border bg-sidebar text-sidebar-foreground transition-[width] duration-150 md:flex",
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
        className="fixed inset-y-0 left-0 right-auto m-0 h-dvh max-h-none w-sidebar max-w-full flex-col border-r border-sidebar-border bg-sidebar text-sidebar-foreground shadow-raised backdrop:bg-foreground/40 open:flex"
      >
        <div className="flex h-14 shrink-0 items-center justify-between border-b border-sidebar-border px-3">
          <Link
            href="/dashboard"
            className="flex items-center gap-2 font-semibold tracking-tight text-sidebar-foreground"
            onClick={() => drawer.current?.close()}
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
        {drawerOpen && navigation(false, () => drawer.current?.close())}
      </dialog>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex min-h-14 items-center justify-between gap-2 border-b border-border bg-surface px-3 sm:px-6">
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

          <div className="flex shrink-0 items-center gap-2">
            {context?.user ? (
              <DropdownMenu
                triggerLabel="Account menu"
                className="hidden sm:inline-block"
                triggerClassName="h-8 gap-2 border-border bg-surface-subtle px-2 hover:bg-surface-hover"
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

        <main key={context?.active_organization?.id} className="w-full min-w-0 flex-1 p-3 sm:p-6">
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
