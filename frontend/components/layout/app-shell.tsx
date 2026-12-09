"use client";

import {
  BarChart3,
  Bot,
  Briefcase,
  Building2,
  ClipboardList,
  Factory,
  Landmark,
  LayoutDashboard,
  Menu,
  Package,
  Settings,
  ShoppingCart,
  Users,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ComponentType, ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { useWorkspaceStore } from "@/stores/workspace-store";

interface NavItem {
  label: string;
  href: string;
  icon: ComponentType<{ className?: string }>;
  phase: string;
}

const NAVIGATION_ITEMS: NavItem[] = [
  { label: "Overview", href: "/dashboard", icon: LayoutDashboard, phase: "Core" },
  { label: "CRM", href: "/dashboard?module=crm", icon: Users, phase: "Phase 2" },
  { label: "Sales", href: "/dashboard?module=sales", icon: ShoppingCart, phase: "Phase 2" },
  { label: "Inventory", href: "/dashboard?module=inventory", icon: Package, phase: "Phase 3" },
  { label: "Procurement", href: "/dashboard?module=procurement", icon: ClipboardList, phase: "Phase 3" },
  { label: "Finance & GL", href: "/dashboard?module=finance", icon: Landmark, phase: "Phase 3" },
  { label: "HRMS", href: "/dashboard?module=hrms", icon: Building2, phase: "Phase 4" },
  { label: "Projects", href: "/dashboard?module=projects", icon: Briefcase, phase: "Phase 4" },
  { label: "Manufacturing", href: "/dashboard?module=manufacturing", icon: Factory, phase: "Phase 4" },
  { label: "Analytics", href: "/dashboard?module=analytics", icon: BarChart3, phase: "Phase 2+" },
  { label: "AI Assistant", href: "/dashboard?module=ai", icon: Bot, phase: "Phase 5" },
  { label: "Settings", href: "/dashboard?module=settings", icon: Settings, phase: "Phase 1" },
];

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { sidebarCollapsed, toggleSidebar, activeTenantName } = useWorkspaceStore();

  return (
    <div className="flex min-h-screen bg-background text-foreground">
      <aside
        aria-label="Primary Sidebar"
        className={cn(
          "flex flex-col border-r bg-card transition-all duration-200",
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
          >
            <Menu className="h-4 w-4" />
          </Button>
        </div>

        <nav className="flex-1 space-y-1 p-2">
          {NAVIGATION_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = pathname === item.href;
            return (
              <Link
                key={item.label}
                href={item.href}
                className={cn(
                  "flex items-center justify-between rounded-md px-2.5 py-2 text-sm transition-colors hover:bg-accent hover:text-accent-foreground",
                  isActive ? "bg-accent font-medium text-accent-foreground" : "text-muted-foreground"
                )}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4 shrink-0" />
                  {!sidebarCollapsed ? <span>{item.label}</span> : null}
                </span>
                {!sidebarCollapsed ? (
                  <span className="text-[11px] text-muted-foreground">{item.phase}</span>
                ) : null}
              </Link>
            );
          })}
        </nav>
      </aside>

      <div className="flex flex-1 flex-col">
        <header className="flex h-14 items-center justify-between border-b bg-card px-6">
          <div className="flex items-center gap-3">
            <Badge variant="outline">{activeTenantName}</Badge>
            <span className="text-xs text-muted-foreground">
              Phase 0 Foundation
            </span>
          </div>
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" asChild>
              <Link href="/login">Sign In</Link>
            </Button>
          </div>
        </header>

        <main className="flex-1 p-6">{children}</main>
      </div>
    </div>
  );
}
