"use client";

import { useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { AppShell } from "@/components/layout/app-shell";
import { useAuth } from "@/hooks/use-auth";

export default function DashboardLayout({ children }: { children: ReactNode }) {
  const router = useRouter();
  const { context, isLoading, isError } = useAuth();

  useEffect(() => {
    if (!isLoading && (isError || !context)) {
      router.replace("/login");
    }
  }, [isLoading, isError, context, router]);

  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-muted-foreground">
        Verifying authenticated session...
      </div>
    );
  }

  if (!context) {
    return null;
  }

  return <AppShell>{children}</AppShell>;
}
