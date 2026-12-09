"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { AUTH_QUERY_KEY, useAuth } from "@/hooks/use-auth";
import { listMySessions, revokeMySession } from "@/services/auth";
import { updateMyProfile } from "@/services/platform";

export default function ProfileAndSessionsPage() {
  const queryClient = useQueryClient();
  const { context } = useAuth();
  const [fullName, setFullName] = useState(context?.user.profile?.full_name ?? "");
  const [jobTitle, setJobTitle] = useState(context?.user.profile?.job_title ?? "");

  const sessionsQuery = useQuery({
    queryKey: ["auth", "sessions"],
    queryFn: listMySessions,
  });

  const profileMutation = useMutation({
    mutationFn: updateMyProfile,
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: AUTH_QUERY_KEY });
    },
  });

  const revokeMutation = useMutation({
    mutationFn: revokeMySession,
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["auth", "sessions"] });
      await queryClient.invalidateQueries({ queryKey: AUTH_QUERY_KEY });
    },
  });

  function handleSaveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    profileMutation.mutate({
      full_name: fullName || undefined,
      job_title: jobTitle || undefined,
    });
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Profile & Active Sessions"
        description="Manage your global user profile and revoke active authentication sessions."
      />

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>User Profile</CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleSaveProfile} className="space-y-4">
              <div className="space-y-1.5">
                <Label htmlFor="profileEmail">Email</Label>
                <Input id="profileEmail" value={context?.user.email ?? ""} disabled />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="profileName">Full Name</Label>
                <Input
                  id="profileName"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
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
            <CardTitle>Authentication Sessions</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {(sessionsQuery.data ?? []).map((sess) => (
              <div
                key={sess.id}
                className="flex items-center justify-between rounded-md border p-3 text-xs"
              >
                <div className="space-y-0.5">
                  <p className="font-mono">{sess.id}</p>
                  <p className="text-muted-foreground">IP: {sess.ip_address ?? "—"}</p>
                </div>
                {sess.revoked_at ? (
                  <Badge variant="outline">Revoked</Badge>
                ) : (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => revokeMutation.mutate(sess.id)}
                  >
                    {sess.id === context?.session_id ? "Revoke Current" : "Revoke"}
                  </Button>
                )}
              </div>
            ))}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
