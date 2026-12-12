import { Calendar } from "lucide-react";
import * as React from "react";

import { cn } from "@/lib/utils";

export const DateInput = React.forwardRef<
  HTMLInputElement,
  Omit<React.InputHTMLAttributes<HTMLInputElement>, "type">
>(({ className, ...props }, ref) => (
  <div className="relative flex w-full items-center">
    <Calendar
      className="pointer-events-none absolute left-3 h-4 w-4 text-muted-foreground"
      aria-hidden="true"
    />
    <input
      ref={ref}
      type="date"
      className={cn(
        "flex min-h-[44px] w-full rounded-md border border-border-strong bg-surface py-1.5 pl-9 pr-3 text-sm tabular-nums text-foreground shadow-card transition-[border-color,box-shadow] duration-150 focus-visible:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-card disabled:cursor-not-allowed disabled:bg-surface-subtle disabled:opacity-60 aria-[invalid=true]:border-danger sm:h-9 sm:min-h-0",
        className
      )}
      {...props}
    />
  </div>
));
DateInput.displayName = "DateInput";
