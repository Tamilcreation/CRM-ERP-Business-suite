import type { Metadata } from "next";
import type { ReactNode } from "react";

import { Providers } from "@/components/providers";
import { THEME_INIT_SCRIPT } from "@/lib/theme";
import "@/styles/globals.css";
import "@/styles/crm-tokens.css";

export const metadata: Metadata = {
  title: "Business Suite | Enterprise ERP + CRM",
  description:
    "Multi-tenant Enterprise Resource Planning and Customer Relationship Management platform.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
