import { create } from "zustand";

export const SIDEBAR_STORAGE_KEY = "bs_sidebar_collapsed";

function readSidebarPreference(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return window.localStorage.getItem(SIDEBAR_STORAGE_KEY) === "true";
  } catch {
    return false;
  }
}

function writeSidebarPreference(collapsed: boolean): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(SIDEBAR_STORAGE_KEY, collapsed ? "true" : "false");
  } catch {
    // Ignore restricted storage errors.
  }
}

export interface WorkspaceState {
  sidebarCollapsed: boolean;
  activeTenantId: string | null;
  activeTenantName: string;
  hydrateSidebar: () => void;
  toggleSidebar: () => void;
  setActiveTenant: (tenantId: string | null, tenantName: string) => void;
}

export const useWorkspaceStore = create<WorkspaceState>((set) => ({
  sidebarCollapsed: false,
  activeTenantId: null,
  activeTenantName: "Platform Workspace",
  hydrateSidebar: () => set({ sidebarCollapsed: readSidebarPreference() }),
  toggleSidebar: () =>
    set((state) => {
      const next = !state.sidebarCollapsed;
      writeSidebarPreference(next);
      return { sidebarCollapsed: next };
    }),
  setActiveTenant: (tenantId, tenantName) =>
    set({ activeTenantId: tenantId, activeTenantName: tenantName }),
}));
