import { type ClassValue, clsx } from "clsx";
import { twMerge } from "tailwind-merge";

/** Merge Tailwind CSS class names deterministically (shadcn/ui standard helper). */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
