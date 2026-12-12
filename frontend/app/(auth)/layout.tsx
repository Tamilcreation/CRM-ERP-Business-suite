import { ShieldCheck } from "lucide-react";
import type { ReactNode } from "react";

export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <main className="flex min-h-screen w-full flex-col items-center justify-center bg-background px-4 py-8 text-foreground sm:p-6">
      <div className="w-full max-w-md space-y-5">
        <div className="flex items-center justify-center gap-2.5 text-center">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary text-primary-foreground shadow-card">
            <ShieldCheck className="h-5 w-5" aria-hidden="true" />
          </div>
          <span className="text-lg font-semibold tracking-tight text-foreground">
            Business Suite
          </span>
        </div>
        {children}
      </div>
    </main>
  );
}
