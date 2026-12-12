"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Mail, MailCheck, UserPlus, Users } from "lucide-react";
import { useState, type FormEvent } from "react";

import { PageHeader } from "@/components/layout/page-header";
import { Badge, type BadgeProps } from "@/components/ui/badge";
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
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { AUTH_QUERY_KEY, useAuth } from "@/hooks/use-auth";
import { ApiClientError } from "@/services/api-client";
import {
  acceptInvitationToken,
  assignMembershipRoles,
  createInvitation,
  listInvitations,
  listMemberships,
  listRoles,
  revokeInvitation,
  updateMembershipStatus,
} from "@/services/platform";
import { toast } from "@/stores/toast-store";
import type { Invitation, MembershipMember } from "@/types/api";

type PendingConfirmAction =
  | {
      type: "role";
      member: MembershipMember;
      nextRoleId: string;
      nextRoleName: string;
    }
  | {
      type: "suspend";
      member: MembershipMember;
    }
  | {
      type: "revoke_invite";
      invitation: Invitation;
    };

function getErrorMessage(error: unknown, fallback: string): string {
  return error instanceof ApiClientError ? error.message : fallback;
}

function getMembershipStatusVariant(status: string): BadgeProps["variant"] {
  if (status === "active") return "success";
  if (status === "suspended") return "warning";
  if (status === "revoked") return "danger";
  return "outline";
}

function getInvitationStatusVariant(status: string): BadgeProps["variant"] {
  if (status === "accepted") return "success";
  if (status === "pending") return "warning";
  if (status === "revoked") return "danger";
  return "outline";
}

export default function UsersAndMembershipsPage() {
  const queryClient = useQueryClient();
  const { context, hasPermission } = useAuth();
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRoleId, setInviteRoleId] = useState("");
  const [acceptToken, setAcceptToken] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState("");
  const [confirmAction, setConfirmAction] = useState<PendingConfirmAction | null>(null);

  const canReadMembers = hasPermission("users:membership:read");
  const canManageMembers = hasPermission("users:membership:manage");
  const canReadInvites = hasPermission("users:invitation:read");
  const canCreateInvites = hasPermission("users:invitation:create");
  const canManageInvites = hasPermission("users:invitation:manage");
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
      const msg = `Invitation email dispatched to ${created.email}.`;
      setInviteEmail("");
      setActionError(null);
      setStatusMessage(msg);
      toast({ title: msg, variant: "success" });
      await queryClient.invalidateQueries({ queryKey: ["users", "invitations", orgId] });
    },
    onError: (err) => {
      setActionError(getErrorMessage(err, "Failed to create invitation."));
    },
  });

  const acceptMutation = useMutation({
    mutationFn: acceptInvitationToken,
    onSuccess: async () => {
      const msg = "Invitation accepted. You can switch to the new organization above.";
      setAcceptToken("");
      setActionError(null);
      setStatusMessage(msg);
      toast({ title: msg, variant: "success" });
      await queryClient.invalidateQueries({ queryKey: AUTH_QUERY_KEY });
    },
    onError: (err) => {
      setActionError(getErrorMessage(err, "Failed to accept invitation."));
    },
  });

  const statusMutation = useMutation({
    mutationFn: ({ id, status }: { id: string; status: "active" | "suspended" | "revoked" }) =>
      updateMembershipStatus(id, status),
    onSuccess: async (updated) => {
      const msg = `Membership status updated to ${updated.status}.`;
      setActionError(null);
      setStatusMessage(msg);
      toast({ title: msg, variant: "success" });
      await queryClient.invalidateQueries({ queryKey: ["users", "memberships", orgId] });
    },
    onError: (err) => {
      setActionError(getErrorMessage(err, "Failed to update membership."));
    },
  });

  const roleAssignMutation = useMutation({
    mutationFn: ({ membershipId, roleId }: { membershipId: string; roleId: string }) =>
      assignMembershipRoles(membershipId, roleId ? [roleId] : []),
    onSuccess: async () => {
      const msg = "Member role updated.";
      setActionError(null);
      setStatusMessage(msg);
      toast({ title: msg, variant: "success" });
      await queryClient.invalidateQueries({ queryKey: ["users", "memberships", orgId] });
    },
    onError: (err) => {
      setActionError(getErrorMessage(err, "Failed to assign role."));
    },
  });

  const revokeInviteMutation = useMutation({
    mutationFn: revokeInvitation,
    onSuccess: async (revoked) => {
      const msg = `Invitation for ${revoked.email} revoked.`;
      setActionError(null);
      setStatusMessage(msg);
      toast({ title: msg, variant: "success" });
      await queryClient.invalidateQueries({ queryKey: ["users", "invitations", orgId] });
    },
    onError: (err) => {
      setActionError(getErrorMessage(err, "Failed to revoke invitation."));
    },
  });

  function handleInviteSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setActionError(null);
    inviteMutation.mutate({
      email: inviteEmail,
      role_id: inviteRoleId || null,
    });
  }

  function handleAcceptSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setActionError(null);
    acceptMutation.mutate(acceptToken);
  }

  function handleRoleSelectChange(member: MembershipMember, nextRoleId: string) {
    const currentRoleId = member.role_ids[0] ?? "";
    if (nextRoleId === currentRoleId) return;
    setActionError(null);

    if (member.role_ids.length > 0 || nextRoleId === "") {
      const matchedRole = rolesQuery.data?.items.find((role) => role.id === nextRoleId);
      setConfirmAction({
        type: "role",
        member,
        nextRoleId,
        nextRoleName: matchedRole ? matchedRole.name : "No role",
      });
      return;
    }

    roleAssignMutation.mutate({ membershipId: member.id, roleId: nextRoleId });
  }

  async function handleConfirmAction() {
    if (!confirmAction) return;
    try {
      if (confirmAction.type === "role") {
        await roleAssignMutation.mutateAsync({
          membershipId: confirmAction.member.id,
          roleId: confirmAction.nextRoleId,
        });
      } else if (confirmAction.type === "suspend") {
        await statusMutation.mutateAsync({
          id: confirmAction.member.id,
          status: "suspended",
        });
      } else {
        await revokeInviteMutation.mutateAsync(confirmAction.invitation.id);
      }
    } catch {
      // Errors are surfaced via setActionError in mutation onError.
    } finally {
      setConfirmAction(null);
    }
  }

  const members = membershipsQuery.data?.items ?? [];
  const invitations = invitationsQuery.data?.items ?? [];
  const roles = rolesQuery.data?.items ?? [];

  const isConfirmPending =
    roleAssignMutation.isPending ||
    statusMutation.isPending ||
    revokeInviteMutation.isPending;

  let confirmTitle = "";
  let confirmDescription = "";
  let confirmLabel = "Confirm";
  if (confirmAction?.type === "role") {
    confirmTitle =
      confirmAction.nextRoleId === "" ? "Remove member role" : "Change member role";
    confirmDescription =
      confirmAction.nextRoleId === ""
        ? `Remove assigned roles from ${confirmAction.member.email}? They may lose tenant permissions immediately.`
        : `Replace current role(s) for ${confirmAction.member.email} with ${confirmAction.nextRoleName}?`;
    confirmLabel =
      confirmAction.nextRoleId === "" ? "Remove Role" : "Confirm Role Change";
  } else if (confirmAction?.type === "suspend") {
    confirmTitle = "Suspend organization member";
    confirmDescription = `Suspend ${confirmAction.member.email}? They will lose access to this organization until reactivated.`;
    confirmLabel = "Suspend Member";
  } else if (confirmAction?.type === "revoke_invite") {
    confirmTitle = "Revoke pending invitation";
    confirmDescription = `Revoke the pending invitation for ${confirmAction.invitation.email}? The invitation token will no longer work.`;
    confirmLabel = "Revoke Invitation";
  }

  return (
    <div className="space-y-6">
      <div className="sr-only" role="status" aria-live="polite">
        {statusMessage}
      </div>

      <PageHeader
        breadcrumbs={
          <Breadcrumbs
            items={[
              { label: "Overview", href: "/dashboard" },
              { label: "Users & Invites" },
            ]}
          />
        }
        title="Users, Memberships & Invitations"
        description="Tenant-scoped organization memberships and invitation workflows."
      />

      {actionError ? (
        <ErrorState
          title=""
          message={actionError}
          action={
            <Button type="button" variant="ghost" size="sm" onClick={() => setActionError(null)}>
              Dismiss
            </Button>
          }
        />
      ) : null}

      <div className="grid gap-6 lg:grid-cols-2">
        {canCreateInvites ? (
          <Card>
            <CardHeader>
              <div className="flex items-start justify-between gap-2">
                <div className="space-y-1">
                  <CardTitle>Invite Member</CardTitle>
                  <CardDescription>
                    Generates a SHA-256 hashed invitation token for the active organization.
                  </CardDescription>
                </div>
                <UserPlus className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              </div>
            </CardHeader>
            <CardContent className="space-y-4">
              <form onSubmit={handleInviteSubmit} className="space-y-4">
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
                  <Select
                    id="inviteRole"
                    value={inviteRoleId}
                    onChange={(e) => setInviteRoleId(e.target.value)}
                  >
                    <option value="">Default Member Role</option>
                    {roles.map((role) => (
                      <option key={role.id} value={role.id}>
                        {role.name}
                      </option>
                    ))}
                  </Select>
                </div>
                <Button type="submit" disabled={inviteMutation.isPending}>
                  {inviteMutation.isPending ? "Sending..." : "Send Invitation"}
                </Button>
              </form>
            </CardContent>
          </Card>
        ) : null}

        <Card>
          <CardHeader>
            <div className="flex items-start justify-between gap-2">
              <div className="space-y-1">
                <CardTitle>Accept Invitation</CardTitle>
                <CardDescription>
                  Paste an invitation token issued for your email address to join an organization.
                </CardDescription>
              </div>
              <MailCheck className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            </div>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleAcceptSubmit} className="space-y-4">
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
                {acceptMutation.isPending ? "Accepting..." : "Accept Invitation"}
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>

      {canReadMembers ? (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="space-y-1">
                <CardTitle>Organization Members</CardTitle>
                <CardDescription>
                  Active and historical memberships in this organization.
                </CardDescription>
              </div>
              {!membershipsQuery.isLoading && !membershipsQuery.isError ? (
                <Badge variant="outline" className="tabular-nums">
                  {membershipsQuery.data?.meta.total ?? members.length}{" "}
                  {(membershipsQuery.data?.meta.total ?? members.length) === 1
                    ? "member"
                    : "members"}
                </Badge>
              ) : null}
            </div>
          </CardHeader>
          <CardContent className="space-y-3">
            {membershipsQuery.isLoading ? (
              <div className="space-y-2.5" aria-label="Loading organization members">
                <Skeleton className="h-16 w-full" />
                <Skeleton className="h-16 w-full" />
                <Skeleton className="h-16 w-full" />
              </div>
            ) : membershipsQuery.isError ? (
              <ErrorState
                title="Unable to load organization members"
                message={getErrorMessage(
                  membershipsQuery.error,
                  "Unable to load organization members."
                )}
                onRetry={() => void membershipsQuery.refetch()}
              />
            ) : members.length === 0 ? (
              <EmptyState
                title="No organization members"
                description="Send an invitation above to add team members to this workspace."
                icon={<Users className="h-5 w-5" />}
                className="border-dashed shadow-none"
              />
            ) : (
              members.map((member) => (
                <div
                  key={member.id}
                  className="flex min-w-0 flex-col gap-3 rounded-md border border-border bg-surface-subtle/40 p-3.5 text-sm sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0 space-y-1">
                    <p className="truncate font-medium text-foreground">{member.full_name}</p>
                    <p className="truncate text-xs text-muted-foreground">{member.email}</p>
                    <div className="flex flex-wrap gap-1.5 pt-0.5">
                      <Badge variant={getMembershipStatusVariant(member.status)}>
                        {member.status}
                      </Badge>
                      {member.role_names.map((roleName) => (
                        <Badge key={roleName} variant="secondary">
                          {roleName}
                        </Badge>
                      ))}
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2 sm:shrink-0">
                    {canAssignRoles && rolesQuery.data ? (
                      <div className="w-full min-w-[11rem] sm:w-48">
                        <Select
                          aria-label={`Assign role for ${member.email}`}
                          value={member.role_ids[0] ?? ""}
                          disabled={roleAssignMutation.isPending}
                          onChange={(e) => handleRoleSelectChange(member, e.target.value)}
                        >
                          <option value="">Select role...</option>
                          {rolesQuery.data.items.map((role) => (
                            <option key={role.id} value={role.id}>
                              {role.name}
                            </option>
                          ))}
                        </Select>
                      </div>
                    ) : null}
                    {canManageMembers && member.user_id !== context?.user.id ? (
                      <Button
                        type="button"
                        size="sm"
                        variant={member.status === "active" ? "outline" : "primary"}
                        disabled={statusMutation.isPending}
                        onClick={() => {
                          setActionError(null);
                          if (member.status === "active") {
                            setConfirmAction({ type: "suspend", member });
                          } else {
                            statusMutation.mutate({ id: member.id, status: "active" });
                          }
                        }}
                      >
                        {member.status === "active" ? "Suspend" : "Activate"}
                      </Button>
                    ) : null}
                  </div>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      ) : null}

      {canReadInvites ? (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="space-y-1">
                <CardTitle>Invitations</CardTitle>
                <CardDescription>
                  Pending and completed organization invitations.
                </CardDescription>
              </div>
              {!invitationsQuery.isLoading && !invitationsQuery.isError ? (
                <Badge variant="outline" className="tabular-nums">
                  {invitationsQuery.data?.meta.total ?? invitations.length}{" "}
                  {(invitationsQuery.data?.meta.total ?? invitations.length) === 1
                    ? "invitation"
                    : "invitations"}
                </Badge>
              ) : null}
            </div>
          </CardHeader>
          <CardContent className="space-y-3">
            {invitationsQuery.isLoading ? (
              <div className="space-y-2.5" aria-label="Loading invitations">
                <Skeleton className="h-14 w-full" />
                <Skeleton className="h-14 w-full" />
              </div>
            ) : invitationsQuery.isError ? (
              <ErrorState
                title="Unable to load invitations"
                message={getErrorMessage(
                  invitationsQuery.error,
                  "Unable to load invitations."
                )}
                onRetry={() => void invitationsQuery.refetch()}
              />
            ) : invitations.length === 0 ? (
              <EmptyState
                title="No invitations yet"
                description="Sent organization invitations and their delivery status will appear here."
                icon={<Mail className="h-5 w-5" />}
                className="border-dashed shadow-none"
              />
            ) : (
              invitations.map((inv) => (
                <div
                  key={inv.id}
                  className="flex min-w-0 flex-col gap-3 rounded-md border border-border bg-surface-subtle/40 p-3.5 text-sm sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0 space-y-0.5">
                    <p className="truncate font-medium text-foreground">{inv.email}</p>
                    <p className="text-xs text-muted-foreground">
                      Expires {new Date(inv.expires_at).toLocaleDateString()}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2 sm:shrink-0">
                    <Badge variant={getInvitationStatusVariant(inv.status)}>{inv.status}</Badge>
                    {canManageInvites && inv.status === "pending" ? (
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        disabled={revokeInviteMutation.isPending}
                        onClick={() => {
                          setActionError(null);
                          setConfirmAction({ type: "revoke_invite", invitation: inv });
                        }}
                      >
                        Revoke
                      </Button>
                    ) : null}
                  </div>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      ) : null}

      <ConfirmDialog
        open={Boolean(confirmAction)}
        onClose={() => setConfirmAction(null)}
        onConfirm={() => void handleConfirmAction()}
        title={confirmTitle}
        description={confirmDescription}
        confirmLabel={confirmLabel}
        variant="danger"
        loading={isConfirmPending}
      />
    </div>
  );
}
