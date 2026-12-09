"use client";

import Link from "next/link";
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

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setStatusMessage(
      "Authentication endpoints (/api/v1/auth/login) with HttpOnly cookies and CSRF protection will be activated in Phase 1."
    );
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between">
          <CardTitle className="text-xl">Sign in to Business Suite</CardTitle>
          <Badge variant="secondary">Phase 0 Shell</Badge>
        </div>
        <CardDescription>
          Enterprise ERP + CRM workspace authentication (HttpOnly cookie + CSRF ready).
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="email">Work Email</Label>
            <Input
              id="email"
              type="email"
              autoComplete="email"
              placeholder="user@organization.com"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="password">Password</Label>
            <Input
              id="password"
              type="password"
              autoComplete="current-password"
              required
            />
          </div>
          {statusMessage ? (
            <p className="rounded-md border bg-muted p-3 text-xs text-muted-foreground">
              {statusMessage}
            </p>
          ) : null}
          <Button type="submit" className="w-full">
            Continue
          </Button>
          <div className="text-center">
            <Link
              href="/dashboard"
              className="text-xs text-muted-foreground underline hover:text-foreground"
            >
              Return to workspace overview
            </Link>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
