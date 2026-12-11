"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { AUTH_QUERY_KEY } from "@/hooks/use-auth";
import { ApiClientError } from "@/services/api-client";
import { loginAccount, registerAccount } from "@/services/auth";

interface ValidationErrorItem {
  loc?: unknown;
  msg?: unknown;
}

const FIELD_LABELS: Record<string, string> = {
  full_name: "Full Name",
  email: "Work Email",
  password: "Password",
};

function parseAuthError(error: unknown): {
  summary: string;
  fieldErrors: Record<string, string>;
} {
  if (!(error instanceof ApiClientError)) {
    return {
      summary: "Unable to reach authentication service.",
      fieldErrors: {},
    };
  }

  if (error.status >= 500) {
    const refPart = error.requestId ? `, request ID: ${error.requestId}` : "";
    return {
      summary: `Authentication service encountered an unexpected error (HTTP ${error.status}${refPart}).`,
      fieldErrors: {},
    };
  }

  const fieldErrors: Record<string, string> = {};

  if (error.status === 422 && Array.isArray(error.details)) {
    const messages: string[] = [];
    for (const rawItem of error.details as ValidationErrorItem[]) {
      if (!rawItem || typeof rawItem !== "object") continue;
      const rawMsg =
        typeof rawItem.msg === "string"
          ? rawItem.msg.replace(/^Value error,\s*/i, "")
          : null;
      if (!rawMsg) continue;

      let fieldKey = "";
      if (Array.isArray(rawItem.loc)) {
        const parts = rawItem.loc.filter((part): part is string => typeof part === "string");
        fieldKey = parts[parts.length - 1] ?? "";
      }

      if (fieldKey && !(fieldKey in fieldErrors)) {
        fieldErrors[fieldKey] = rawMsg;
      }
      const label = FIELD_LABELS[fieldKey] ?? fieldKey;
      messages.push(label ? `${label}: ${rawMsg}` : rawMsg);
    }

    if (messages.length > 0) {
      return {
        summary: messages.join(" "),
        fieldErrors,
      };
    }
  }

  if (error.status === 400 && Array.isArray(error.details)) {
    const stringDetails = error.details.filter(
      (item): item is string => typeof item === "string" && item.length > 0
    );
    if (stringDetails.length > 0) {
      const joined = stringDetails.join(" ");
      if (error.message.toLowerCase().includes("password")) {
        fieldErrors.password = joined;
      }
      return {
        summary: joined,
        fieldErrors,
      };
    }
  }

  return {
    summary: error.message,
    fieldErrors,
  };
}

export default function LoginPage() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [infoMessage, setInfoMessage] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage(null);
    setFieldErrors({});
    setInfoMessage(null);
    setSubmitting(true);

    try {
      if (mode === "register") {
        await registerAccount({ email, password, full_name: fullName });
        setMode("login");
        setPassword("");
        setInfoMessage("Account created. Sign in with your email and password.");
      } else {
        const context = await loginAccount({ email, password });
        queryClient.setQueryData(AUTH_QUERY_KEY, context);
        router.replace("/dashboard");
      }
    } catch (error) {
      const parsed = parseAuthError(error);
      setErrorMessage(parsed.summary);
      setFieldErrors(parsed.fieldErrors);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between">
          <CardTitle className="text-xl">
            {mode === "login" ? "Sign in to Business Suite" : "Create your account"}
          </CardTitle>
          <Badge variant="secondary">HttpOnly + CSRF</Badge>
        </div>
        <CardDescription>
          {mode === "login"
            ? "Authenticate with your global Business Suite credentials."
            : "Register a global identity before creating or joining an organization."}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSubmit} className="space-y-4">
          {mode === "register" ? (
            <div className="space-y-2">
              <Label htmlFor="fullName">Full Name</Label>
              <Input
                id="fullName"
                type="text"
                autoComplete="name"
                placeholder="Alex Morgan"
                value={fullName}
                onChange={(event) => setFullName(event.target.value)}
                aria-invalid={Boolean(fieldErrors.full_name)}
                required
              />
              {fieldErrors.full_name ? (
                <p className="text-xs text-destructive" role="alert">
                  {fieldErrors.full_name}
                </p>
              ) : null}
            </div>
          ) : null}

          <div className="space-y-2">
            <Label htmlFor="email">Work Email</Label>
            <Input
              id="email"
              type="email"
              autoComplete="email"
              placeholder="name@company.com"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              aria-invalid={Boolean(fieldErrors.email)}
              required
            />
            {fieldErrors.email ? (
              <p className="text-xs text-destructive" role="alert">
                {fieldErrors.email}
              </p>
            ) : null}
          </div>

          <div className="space-y-2">
            <Label htmlFor="password">Password</Label>
            <Input
              id="password"
              type="password"
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              aria-invalid={Boolean(fieldErrors.password)}
              required
            />
            {mode === "register" ? (
              <p className="text-xs text-muted-foreground">
                Must be at least 12 characters and include uppercase, lowercase, a digit,
                and a special character.
              </p>
            ) : null}
            {fieldErrors.password ? (
              <p className="text-xs text-destructive" role="alert">
                {fieldErrors.password}
              </p>
            ) : null}
          </div>

          {errorMessage ? (
            <p
              className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-xs text-destructive"
              role="alert"
            >
              {errorMessage}
            </p>
          ) : null}

          {infoMessage ? (
            <p className="rounded-md border bg-muted p-3 text-xs text-foreground">
              {infoMessage}
            </p>
          ) : null}

          <Button type="submit" className="w-full" disabled={submitting}>
            {submitting
              ? "Please wait..."
              : mode === "login"
                ? "Sign In"
                : "Create Account"}
          </Button>

          <div className="text-center">
            <button
              type="button"
              onClick={() => {
                setMode(mode === "login" ? "register" : "login");
                setErrorMessage(null);
                setFieldErrors({});
                setInfoMessage(null);
              }}
              className="text-xs text-muted-foreground underline hover:text-foreground"
            >
              {mode === "login"
                ? "Need an account? Register here"
                : "Already have an account? Sign in"}
            </button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
