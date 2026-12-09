import { create } from "zustand";

export interface WorkspaceState {
  sidebarCollapsed: boolean;
  activeTenantId: string | null;
  activeTenantName: string;
  toggleSidebar: () => void;
  setActiveTenant: (tenantId: string | null, tenantName: string) => void;
}

export const useWorkspaceStore = create<WorkspaceState>((set) => ({
  sidebarCollapsed: false,
  activeTenantId: null,
  activeTenantName: "Platform Workspace",
  toggleSidebar: () =>
    set((state) => ({ sidebarCollapsed: !state.sidebarCollapsed })),
  setActiveTenant: (tenantId, tenantName) =>
    set({ activeTenantId: tenantId, activeTenantName: tenantName }),
}));
