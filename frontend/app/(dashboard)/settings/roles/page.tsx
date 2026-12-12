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
import { useAuth } from "@/hooks/use-auth";
import { ApiClientError } from "@/services/api-client";
import { createRole, listPermissions, listRoles } from "@/services/platform";

export default function RolesAndRbacPage() {
  const queryClient = useQueryClient();
  const { context, hasPermission } = useAuth();
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [selectedPermissions, setSelectedPermissions] = useState<string[]>([]);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const orgId = context?.active_organization?.id;
  const canReadRoles = hasPermission("rbac:role:read");
  const canManageRoles = hasPermission("rbac:role:manage");

  const rolesQuery = useQuery({
    queryKey: ["rbac", "roles", orgId],
    queryFn: listRoles,
    enabled: Boolean(orgId && canReadRoles),
  });

  const permissionsQuery = useQuery({
    queryKey: ["rbac", "permissions"],
    queryFn: listPermissions,
  });

  const createRoleMutation = useMutation({
    mutationFn: createRole,
    onSuccess: async () => {
      setName("");
      setSlug("");
      setSelectedPermissions([]);
      setErrorMessage(null);
      await queryClient.invalidateQueries({ queryKey: ["rbac", "roles", orgId] });
    },
    onError: (err) => {
      setErrorMessage(err instanceof ApiClientError ? err.message : "Failed to create role.");
    },
  });

  function togglePermission(code: string) {
    setSelectedPermissions((prev) =>
      prev.includes(code) ? prev.filter((item) => item !== code) : [...prev, code]
    );
  }

  function handleCreateRole(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    createRoleMutation.mutate({
      name,
      slug,
      permission_codes: selectedPermissions,
    });
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Roles & Permissions (RBAC)"
        description="Tenant-scoped roles built from `<module>:<resource>:<action>` permissions."
      />

      {errorMessage ? (
        <p className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
          {errorMessage}
        </p>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Organization Roles</CardTitle>
            <CardDescription>Roles defined for the active tenant.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {(rolesQuery.data?.items ?? []).map((role) => (
              <div key={role.id} className="space-y-2 rounded-md border p-3">
                <div className="flex items-center justify-between">
                  <div>
                    <p className="font-medium text-sm">{role.name}</p>
                    <p className="text-xs text-muted-foreground">{role.slug}</p>
                  </div>
                  {role.is_system ? <Badge variant="secondary">System</Badge> : null}
                </div>
                <div className="flex flex-wrap gap-1">
                  {role.permissions.map((perm) => (
                    <Badge key={perm} variant="outline" className="font-mono text-[11px]">
                      {perm}
                    </Badge>
                  ))}
                </div>
              </div>
            ))}
          </CardContent>
        </Card>

        {canManageRoles ? (
          <Card>
            <CardHeader>
              <CardTitle>Create Custom Role</CardTitle>
              <CardDescription>Select explicit permissions for this role.</CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleCreateRole} className="space-y-4">
                <div className="space-y-1.5">
                  <Label htmlFor="roleName">Role Name</Label>
                  <Input
                    id="roleName"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="Auditor"
                    required
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="roleSlug">Role Slug</Label>
                  <Input
                    id="roleSlug"
                    value={slug}
                    onChange={(e) => setSlug(e.target.value)}
                    placeholder="auditor"
                    pattern="[a-z0-9][a-z0-9_\-]*"
                    minLength={2}
                    maxLength={80}
                    required
                  />
                </div>
                <div className="space-y-2">
                  <Label>Permissions</Label>
                  <div className="max-h-60 space-y-1.5 overflow-y-auto rounded-md border p-3">
                    {(permissionsQuery.data?.items ?? []).map((perm) => (
                      <label key={perm.id} className="flex items-center gap-2 text-xs">
                        <input
                          type="checkbox"
                          checked={selectedPermissions.includes(perm.code)}
                          onChange={() => togglePermission(perm.code)}
                        />
                        <span className="font-mono">{perm.code}</span>
                      </label>
                    ))}
                  </div>
                </div>
                <Button type="submit" disabled={createRoleMutation.isPending}>
                  Create Role
                </Button>
              </form>
            </CardContent>
          </Card>
        ) : null}
      </div>
    </div>
  );
}
