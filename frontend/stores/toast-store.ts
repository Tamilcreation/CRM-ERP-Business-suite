import { create } from "zustand";

export type ToastVariant = "default" | "success" | "warning" | "danger";

export interface ToastItem {
  id: string;
  title: string;
  description?: string;
  variant: ToastVariant;
  durationMs: number;
}

export interface ToastInput {
  title: string;
  description?: string;
  variant?: ToastVariant;
  durationMs?: number;
}

interface ToastStore {
  toasts: ToastItem[];
  addToast: (input: ToastInput) => string;
  dismissToast: (id: string) => void;
  clearToasts: () => void;
}

let counter = 0;

export const useToastStore = create<ToastStore>((set) => ({
  toasts: [],
  addToast: (input) => {
    counter += 1;
    const id = `toast-${Date.now()}-${counter}`;
    const item: ToastItem = {
      id,
      title: input.title,
      description: input.description,
      variant: input.variant ?? "default",
      durationMs: input.durationMs ?? 5000,
    };
    set((state) => ({ toasts: [...state.toasts, item] }));
    return id;
  },
  dismissToast: (id) =>
    set((state) => ({
      toasts: state.toasts.filter((item) => item.id !== id),
    })),
  clearToasts: () => set({ toasts: [] }),
}));

export function toast(input: ToastInput): string {
  return useToastStore.getState().addToast(input);
}
