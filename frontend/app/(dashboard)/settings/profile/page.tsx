"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldAlert, User } from "lucide-react";
import { useState, type FormEvent } from "react";

import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmDialog } from "@/components/ui/modal";
import { Skeleton } from "@/components/ui/skeleton";
import { AUTH_QUERY_KEY, useAuth } from "@/hooks/use-auth";
import { ApiClientError } from "@/services/api-client";
import { listMySessions, revokeMySession } from "@/services/auth";
import { updateMyProfile } from "@/services/platform";
import { toast } from "@/stores/toast-store";
import type { AuthSession } from "@/types/api";

export default function ProfileAndSessionsPage() {
  const queryClient = useQueryClient();
  const { context } = useAuth();
  const [fullName, setFullName] = useState(context?.user.profile?.full_name ?? "");
  const [jobTitle, setJobTitle] = useState(context?.user.profile?.job_title ?? "");
  const [statusMessage, setStatusMessage] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);
  const [confirmSession, setConfirmSession] = useState<AuthSession | null>(null);

  const sessionsQuery = useQuery({
    queryKey: ["auth", "sessions"],
    queryFn: listMySessions,
  });

  const profileMutation = useMutation({
    mutationFn: updateMyProfile,
    onSuccess: async () => {
      setActionError(null);
      setStatusMessage("Profile updated.");
      toast({ title: "Profile updated.", variant: "success" });
      await queryClient.invalidateQueries({ queryKey: AUTH_QUERY_KEY });
    },
    onError: (err) => {
      setActionError(err instanceof ApiClientError ? err.message : "Unable to update profile.");
    },
  });

  const revokeMutation = useMutation({
    mutationFn: revokeMySession,
    onSuccess: async () => {
      setActionError(null);
      setStatusMessage("Session revoked.");
      toast({ title: "Session revoked.", variant: "success" });
      await queryClient.invalidateQueries({ queryKey: ["auth", "sessions"] });
      await queryClient.invalidateQueries({ queryKey: AUTH_QUERY_KEY });
    },
    onError: (err) => {
      setActionError(err instanceof ApiClientError ? err.message : "Unable to revoke session.");
    },
  });

  function handleSaveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setActionError(null);
    profileMutation.mutate({
      full_name: fullName || undefined,
      job_title: jobTitle || undefined,
    });
  }

  async function confirmRevokeSession() {
    if (!confirmSession) return;
    try {
      await revokeMutation.mutateAsync(confirmSession.id);
    } catch {
      // Displayed via actionError banner.
    } finally {
      setConfirmSession(null);
    }
  }

  const isRevokingCurrent = Boolean(confirmSession && confirmSession.id === context?.session_id);

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Overview", href: "/dashboard" },
              { label: "Profile & Sessions" },
            ]}
          />
        }
        title="Profile & Active Sessions"
        description="Manage your global user profile and revoke active authentication sessions."
      />

      {statusMessage ? (
        <p className="sr-only" role="status">
          {statusMessage}
        </p>
      ) : null}

      {actionError ? (
        <ErrorState
          title=""
          message={actionError}
          onRetry={() => setActionError(null)}
          retryLabel="Dismiss"
        />
      ) : null}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between gap-2">
              <div>
                <CardTitle>User Profile</CardTitle>
                <CardDescription>Global identity details shared across workspaces.</CardDescription>
              </div>
              <User className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            </div>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleSaveProfile} className="space-y-4">
              <div className="min-w-0 space-y-1.5">
                <Label htmlFor="profileEmail">Email</Label>
                <Input id="profileEmail" value={context?.user.email ?? ""} disabled />
              </div>
              <div className="min-w-0 space-y-1.5">
                <Label htmlFor="profileName">Full Name</Label>
                <Input
                  id="profileName"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                />
              </div>
              <div className="min-w-0 space-y-1.5">
                <Label htmlFor="profileTitle">Job Title</Label>
                <Input
                  id="profileTitle"
                  value={jobTitle}
                  onChange={(e) => setJobTitle(e.target.value)}
                />
              </div>
              <Button type="submit" disabled={profileMutation.isPending}>
                Save Profile
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle>Authentication Sessions</CardTitle>
                <CardDescription>Active browser and client sessions for this account.</CardDescription>
              </div>
              {sessionsQuery.data ? (
                <Badge variant="outline">{sessionsQuery.data.length} sessions</Badge>
              ) : null}
            </div>
          </CardHeader>
          <CardContent className="space-y-3">
            {sessionsQuery.isLoading ? (
              <div
                className="space-y-2.5"
                aria-busy="true"
                aria-label="Loading authentication sessions"
              >
                <p className="sr-only">Loading authentication sessions…</p>
                <Skeleton className="h-16 w-full" />
                <Skeleton className="h-16 w-full" />
              </div>
            ) : sessionsQuery.isError ? (
              <ErrorState
                title=""
                message={
                  sessionsQuery.error instanceof Error
                    ? sessionsQuery.error.message
                    : "Unable to load authentication sessions."
                }
                onRetry={() => void sessionsQuery.refetch()}
                retryLabel="Retry"
              />
            ) : (sessionsQuery.data ?? []).length === 0 ? (
              <EmptyState
                title="No authentication sessions"
                description="Active sessions will appear here after signing in."
                icon={<ShieldAlert className="h-5 w-5" />}
              />
            ) : (
              (sessionsQuery.data ?? []).map((sess) => {
                const isCurrent = sess.id === context?.session_id;
                return (
                  <div
                    key={sess.id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface-subtle p-3.5 text-xs"
                  >
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="truncate font-mono text-foreground">{sess.id}</span>
                        {isCurrent ? <Badge variant="teal">Current Session</Badge> : null}
                      </div>
                      <p className="text-muted-foreground">IP: {sess.ip_address ?? "—"}</p>
                    </div>
                    {sess.revoked_at ? (
                      <Badge variant="outline">Revoked</Badge>
                    ) : (
                      <Button
                        type="button"
                        size="sm"
                        variant={isCurrent ? "danger" : "outline"}
                        disabled={revokeMutation.isPending}
                        onClick={() => setConfirmSession(sess)}
                      >
                        {isCurrent ? "Revoke Current" : "Revoke"}
                      </Button>
                    )}
                  </div>
                );
              })
            )}
          </CardContent>
        </Card>
      </div>

      <ConfirmDialog
        open={Boolean(confirmSession)}
        onClose={() => setConfirmSession(null)}
        onConfirm={() => void confirmRevokeSession()}
        title={isRevokingCurrent ? "Revoke current session" : "Revoke authentication session"}
        description={
          isRevokingCurrent
            ? "Revoking your current session will end authentication on this browser."
            : `Revoke session ${confirmSession?.id ?? ""}? That device will need to sign in again.`
        }
        confirmLabel={isRevokingCurrent ? "Revoke Current" : "Revoke Session"}
        variant="danger"
        loading={revokeMutation.isPending}
      />
    </div>
  );
}
