"use client";

import {
  Briefcase,
  Handshake,
  Building2,
  Contact,
  LayoutDashboard,
  LogOut,
  Menu,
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
import { useEffect, useRef, useState, type ChangeEvent, type ComponentType, type ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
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
  title?: string;
  items: NavItem[];
}

const NAVIGATION_SECTIONS: NavSection[] = [
  {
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

  function navigation(collapsed: boolean, onNavigate?: () => void) {
    return (
      <nav className="flex-1 space-y-4 overflow-y-auto p-2" aria-label="Workspace Navigation">
        {NAVIGATION_SECTIONS.map((section, idx) => {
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
            <div key={section.title ?? `section-${idx}`} className="space-y-1">
              {section.title && !collapsed ? (
                <p className="px-2.5 pt-2 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                  {section.title}
                </p>
              ) : null}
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
                    aria-current={isActive ? "page" : undefined}
                    className={cn(
                      "flex items-center gap-2.5 rounded-md px-2.5 py-2 text-sm transition-colors hover:bg-accent hover:text-accent-foreground",
                      isActive
                        ? "bg-accent font-medium text-accent-foreground"
                        : "text-muted-foreground"
                    )}
                  >
                    <Icon className="h-4 w-4 shrink-0" />
                    {!collapsed ? <span>{item.label}</span> : null}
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
          "hidden shrink-0 flex-col border-r bg-card transition-[width] duration-200 md:flex",
          sidebarCollapsed ? "w-16" : "w-64"
        )}
      >
        <div className="flex h-14 items-center justify-between border-b px-3">
          {!sidebarCollapsed ? (
            <Link href="/dashboard" className="font-semibold tracking-tight">
              Business Suite
            </Link>
          ) : null}
          <Button
            type="button"
            variant="ghost"
            size="icon"
            onClick={toggleSidebar}
            aria-label="Toggle navigation sidebar"
            aria-expanded={!sidebarCollapsed}
          >
            <Menu className="h-4 w-4" />
          </Button>
        </div>

        {navigation(sidebarCollapsed)}
      </aside>

      <dialog
        ref={drawer}
        id="mobile-navigation"
        aria-label="Navigation sidebar"
        onClose={() => setDrawerOpen(false)}
        className="fixed inset-y-0 left-0 right-auto m-0 h-dvh max-h-none w-64 max-w-full flex-col border-r bg-card text-foreground backdrop:bg-black/40 open:flex"
      >
        <div className="flex h-14 shrink-0 items-center justify-between border-b px-3">
          <Link href="/dashboard" className="font-semibold tracking-tight" onClick={() => drawer.current?.close()}>
            Business Suite
          </Link>
          <Button
            type="button" variant="ghost" size="icon"
            aria-label="Close navigation sidebar"
            onClick={() => drawer.current?.close()}
          >
            <X className="h-4 w-4" />
          </Button>
        </div>
        {drawerOpen && navigation(false, () => drawer.current?.close())}
      </dialog>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex min-h-14 items-center justify-between gap-2 border-b bg-card px-3 sm:px-6">
          <div className="flex min-w-0 flex-1 items-center gap-2 sm:gap-3">
            <Button
              type="button" variant="ghost" size="icon"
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
                <span className="hidden shrink-0 sm:inline">Organization:</span>
                <select
                  aria-label="Active Organization"
                  value={activeOrgId}
                  onChange={handleOrganizationChange}
                  disabled={isSwitchingOrganization}
                  className="h-8 w-full min-w-0 max-w-full truncate rounded-md border border-input bg-background px-2 text-sm text-foreground sm:w-auto"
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
              <Badge variant="outline" className="min-w-0"><span className="truncate">No Organization Selected</span></Badge>
            )}
          </div>

          <div className="flex shrink-0 items-center gap-3">
            {context?.user ? (
              <span className="hidden max-w-40 truncate text-xs text-muted-foreground lg:block">
                {context.user.profile?.full_name ?? context.user.email}
              </span>
            ) : null}
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="shrink-0"
              onClick={handleLogout}
              disabled={isLoggingOut}
            >
              <LogOut className="h-3.5 w-3.5" />
              <span>Sign Out</span>
            </Button>
          </div>
        </header>

        <main key={context?.active_organization?.id} className="w-full min-w-0 flex-1 p-3 sm:p-6">
          {isSwitchingOrganization ? <p role="status">Switching organization...</p> : children}
        </main>
      </div>
    </div>
  );
}
