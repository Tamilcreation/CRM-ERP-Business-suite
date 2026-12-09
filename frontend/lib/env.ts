export const clientEnv = {
  appName: process.env.NEXT_PUBLIC_APP_NAME ?? "Business Suite",
  apiBaseUrl: (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000").replace(/\/+$/, ""),
  apiPrefix: "/api/v1",
} as const;
