"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { PageHeader } from "@/components/layout/page-header";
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
import { AUTH_QUERY_KEY, useAuth } from "@/hooks/use-auth";
import { ApiClientError } from "@/services/api-client";
import {
  acceptInvitationToken,
  assignMembershipRoles,
  createInvitation,
  listInvitations,
  listMemberships,
  listRoles,
  updateMembershipStatus,
} from "@/services/platform";

export default function UsersAndMembershipsPage() {
  const queryClient = useQueryClient();
  const { context, hasPermission } = useAuth();
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRoleId, setInviteRoleId] = useState("");
  const [lastIssuedToken, setLastIssuedToken] = useState<string | null>(null);
  const [acceptToken, setAcceptToken] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);

  const canReadMembers = hasPermission("users:membership:read");
  const canManageMembers = hasPermission("users:membership:manage");
  const canReadInvites = hasPermission("users:invitation:read");
  const canCreateInvites = hasPermission("users:invitation:create");
  const canAssignRoles = hasPermission("rbac:assignment:manage");
  const canReadRoles = hasPermission("rbac:role:read");

  const orgId = context?.active_organization?.id;

  const membershipsQuery = useQuery({
    queryKey: ["users", "memberships", orgId],
    queryFn: listMemberships,
    enabled: Boolean(orgId && canReadMembers),
  });

  const invitationsQuery = useQuery({
    queryKey: ["users", "invitations", orgId],
    queryFn: listInvitations,
    enabled: Boolean(orgId && canReadInvites),
  });

  const rolesQuery = useQuery({
    queryKey: ["rbac", "roles", orgId],
    queryFn: listRoles,
    enabled: Boolean(orgId && canReadRoles),
  });

  const inviteMutation = useMutation({
    mutationFn: createInvitation,
    onSuccess: async (created) => {
      setInviteEmail("");
      setLastIssuedToken(created.invite_token ?? null);
      setFeedback(`Invitation created for ${created.email}.`);
      await queryClient.invalidateQueries({ queryKey: ["users", "invitations", orgId] });
    },
    onError: (err) => {
      setFeedback(err instanceof ApiClientError ? err.message : "Failed to create invitation.");
    },
  });

  const acceptMutation = useMutation({
    mutationFn: acceptInvitationToken,
    onSuccess: async () => {
      setAcceptToken("");
      setFeedback("Invitation accepted. You can switch to the new organization above.");
      await queryClient.invalidateQueries({ queryKey: AUTH_QUERY_KEY });
    },
    onError: (err) => {
      setFeedback(err instanceof ApiClientError ? err.message : "Failed to accept invitation.");
    },
  });

  const statusMutation = useMutation({
    mutationFn: ({ id, status }: { id: string; status: "active" | "suspended" | "revoked" }) =>
      updateMembershipStatus(id, status),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["users", "memberships", orgId] });
    },
    onError: (err) => {
      setFeedback(err instanceof ApiClientError ? err.message : "Failed to update membership.");
    },
  });

  const roleAssignMutation = useMutation({
    mutationFn: ({ membershipId, roleId }: { membershipId: string; roleId: string }) =>
      assignMembershipRoles(membershipId, roleId ? [roleId] : []),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["users", "memberships", orgId] });
    },
    onError: (err) => {
      setFeedback(err instanceof ApiClientError ? err.message : "Failed to assign role.");
    },
  });

  function handleInviteSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    inviteMutation.mutate({
      email: inviteEmail,
      role_id: inviteRoleId || null,
    });
  }

  function handleAcceptSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    acceptMutation.mutate(acceptToken);
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Users, Memberships & Invitations"
        description="Tenant-scoped organization memberships and invitation workflows."
      />

      {feedback ? (
        <p className="rounded-md border bg-muted p-3 text-sm">{feedback}</p>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-2">
        {canCreateInvites ? (
          <Card>
            <CardHeader>
              <CardTitle>Invite Member</CardTitle>
              <CardDescription>
                Generates a SHA-256 hashed invitation token for the active organization.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <form onSubmit={handleInviteSubmit} className="space-y-3">
                <div className="space-y-1.5">
                  <Label htmlFor="inviteEmail">Email</Label>
                  <Input
                    id="inviteEmail"
                    type="email"
                    value={inviteEmail}
                    onChange={(e) => setInviteEmail(e.target.value)}
                    placeholder="colleague@company.com"
                    required
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="inviteRole">Initial Role (optional)</Label>
                  <select
                    id="inviteRole"
                    value={inviteRoleId}
                    onChange={(e) => setInviteRoleId(e.target.value)}
                    className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                  >
                    <option value="">Default Member Role</option>
                    {(rolesQuery.data?.items ?? []).map((role) => (
                      <option key={role.id} value={role.id}>
                        {role.name}
                      </option>
                    ))}
                  </select>
                </div>
                <Button type="submit" disabled={inviteMutation.isPending}>
                  Send Invitation
                </Button>
              </form>
              {lastIssuedToken ? (
                <div className="rounded-md border bg-muted p-3 text-xs">
                  <p className="font-medium">One-time Invitation Token:</p>
                  <code className="break-all">{lastIssuedToken}</code>
                </div>
              ) : null}
            </CardContent>
          </Card>
        ) : null}

        <Card>
          <CardHeader>
            <CardTitle>Accept Invitation</CardTitle>
            <CardDescription>
              Paste an invitation token issued for your email address to join an organization.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleAcceptSubmit} className="space-y-3">
              <div className="space-y-1.5">
                <Label htmlFor="acceptToken">Invitation Token</Label>
                <Input
                  id="acceptToken"
                  value={acceptToken}
                  onChange={(e) => setAcceptToken(e.target.value)}
                  placeholder="Paste invitation token"
                  required
                />
              </div>
              <Button type="submit" variant="outline" disabled={acceptMutation.isPending}>
                Accept Invitation
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>

      {canReadMembers ? (
        <Card>
          <CardHeader>
            <CardTitle>Organization Members</CardTitle>
            <CardDescription>Active and historical memberships in this organization.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {(membershipsQuery.data?.items ?? []).map((member) => (
              <div
                key={member.id}
                className="flex flex-col gap-3 rounded-md border p-3 text-sm sm:flex-row sm:items-center sm:justify-between"
              >
                <div>
                  <p className="font-medium">{member.full_name}</p>
                  <p className="text-xs text-muted-foreground">{member.email}</p>
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    <Badge variant="outline">{member.status}</Badge>
                    {member.role_names.map((r) => (
                      <Badge key={r} variant="secondary">
                        {r}
                      </Badge>
                    ))}
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {canAssignRoles && rolesQuery.data ? (
                    <select
                      aria-label={`Assign role for ${member.email}`}
                      value={member.role_ids[0] ?? ""}
                      onChange={(e) =>
                        roleAssignMutation.mutate({
                          membershipId: member.id,
                          roleId: e.target.value,
                        })
                      }
                      className="h-8 rounded-md border border-input bg-background px-2 text-xs"
                    >
                      <option value="">Select role...</option>
                      {rolesQuery.data.items.map((role) => (
                        <option key={role.id} value={role.id}>
                          {role.name}
                        </option>
                      ))}
                    </select>
                  ) : null}
                  {canManageMembers && member.user_id !== context?.user.id ? (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() =>
                        statusMutation.mutate({
                          id: member.id,
                          status: member.status === "active" ? "suspended" : "active",
                        })
                      }
                    >
                      {member.status === "active" ? "Suspend" : "Activate"}
                    </Button>
                  ) : null}
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      ) : null}

      {canReadInvites ? (
        <Card>
          <CardHeader>
            <CardTitle>Invitations</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {(invitationsQuery.data?.items ?? []).map((inv) => (
              <div
                key={inv.id}
                className="flex items-center justify-between rounded-md border p-3 text-sm"
              >
                <span>{inv.email}</span>
                <Badge variant="outline">{inv.status}</Badge>
              </div>
            ))}
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
