"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, Lock, ShieldCheck, ShieldPlus } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";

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
import { SearchField } from "@/components/ui/search-field";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import { ApiClientError } from "@/services/api-client";
import { createRole, listPermissions, listRoles } from "@/services/platform";
import { toast } from "@/stores/toast-store";
import type { PermissionItem } from "@/types/api";

const ROLE_SLUG_PATTERN = "[a-z0-9][a-z0-9_\\-]*";
const MODULE_ORDER = ["crm", "organizations", "rbac", "users", "audit"] as const;

function getErrorMessage(error: unknown, fallback: string): string {
  return error instanceof ApiClientError ? error.message : fallback;
}

function sortModules(modules: string[]): string[] {
  return [...modules].sort((a, b) => {
    const idxA = MODULE_ORDER.indexOf(a as (typeof MODULE_ORDER)[number]);
    const idxB = MODULE_ORDER.indexOf(b as (typeof MODULE_ORDER)[number]);
    if (idxA !== -1 && idxB !== -1) return idxA - idxB;
    if (idxA !== -1) return -1;
    if (idxB !== -1) return 1;
    return a.localeCompare(b);
  });
}

function groupPermissionCodesByModule(
  codes: readonly string[]
): Array<{ module: string; codes: string[] }> {
  const buckets = new Map<string, string[]>();
  for (const code of codes) {
    const mod = code.split(":")[0]?.trim().toLowerCase() || "other";
    const current = buckets.get(mod) ?? [];
    current.push(code);
    buckets.set(mod, current);
  }
  return sortModules(Array.from(buckets.keys())).map((mod) => ({
    module: mod,
    codes: buckets.get(mod) ?? [],
  }));
}

function groupPermissionsByModule(
  items: readonly PermissionItem[]
): Array<{ module: string; items: PermissionItem[] }> {
  const buckets = new Map<string, PermissionItem[]>();
  for (const item of items) {
    const mod = (item.module || item.code.split(":")[0] || "other").trim().toLowerCase();
    const current = buckets.get(mod) ?? [];
    current.push(item);
    buckets.set(mod, current);
  }
  return sortModules(Array.from(buckets.keys())).map((mod) => ({
    module: mod,
    items: buckets.get(mod) ?? [],
  }));
}

export default function RolesAndRbacPage() {
  const queryClient = useQueryClient();
  const { context, hasPermission } = useAuth();
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [slugError, setSlugError] = useState<string | null>(null);
  const [permissionSearch, setPermissionSearch] = useState("");
  const [selectedPermissions, setSelectedPermissions] = useState<string[]>([]);
  const [collapsedRoleGroups, setCollapsedRoleGroups] = useState<Record<string, boolean>>({});
  const [collapsedFormGroups, setCollapsedFormGroups] = useState<Record<string, boolean>>({});
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState("");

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
    enabled: Boolean(canManageRoles),
  });

  const createRoleMutation = useMutation({
    mutationFn: createRole,
    onSuccess: async (created) => {
      const msg = `Role "${created.name}" created.`;
      setName("");
      setSlug("");
      setSlugError(null);
      setPermissionSearch("");
      setSelectedPermissions([]);
      setErrorMessage(null);
      setStatusMessage(msg);
      toast({ title: msg, variant: "success" });
      await queryClient.invalidateQueries({ queryKey: ["rbac", "roles", orgId] });
    },
    onError: (err) => {
      setErrorMessage(getErrorMessage(err, "Failed to create role."));
    },
  });

  const filteredPermissionGroups = useMemo(() => {
    const query = permissionSearch.trim().toLowerCase();
    const allItems = permissionsQuery.data?.items ?? [];
    const matching = query
      ? allItems.filter(
          (perm) =>
            perm.code.toLowerCase().includes(query) ||
            perm.module.toLowerCase().includes(query) ||
            perm.description.toLowerCase().includes(query)
        )
      : allItems;
    return groupPermissionsByModule(matching);
  }, [permissionSearch, permissionsQuery.data?.items]);

  function togglePermission(code: string) {
    setSelectedPermissions((prev) =>
      prev.includes(code) ? prev.filter((item) => item !== code) : [...prev, code]
    );
  }

  function toggleRoleGroup(key: string) {
    setCollapsedRoleGroups((prev) => ({ ...prev, [key]: !prev[key] }));
  }

  function toggleFormGroup(mod: string) {
    setCollapsedFormGroups((prev) => ({ ...prev, [mod]: !prev[mod] }));
  }

  function handleCreateRole(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSlugError(null);
    setErrorMessage(null);
    createRoleMutation.mutate({
      name,
      slug,
      permission_codes: selectedPermissions,
    });
  }

  const roles = rolesQuery.data?.items ?? [];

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
              { label: "Roles & RBAC" },
            ]}
          />
        }
        title="Roles & Permissions (RBAC)"
        description="Tenant-scoped roles built from <module>:<resource>:<action> permissions."
      />

      {!canReadRoles ? (
        <EmptyState
          title="You do not have access to Roles & RBAC"
          description="The rbac:role:read permission is required to view or manage organization roles."
          icon={<Lock className="h-5 w-5" />}
        />
      ) : (
        <>
          {errorMessage ? (
            <ErrorState
              title=""
              message={errorMessage}
              action={
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setErrorMessage(null)}
                >
                  Dismiss
                </Button>
              }
            />
          ) : null}

          <div className="grid gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="space-y-1">
                    <CardTitle>Organization Roles</CardTitle>
                    <CardDescription>
                      Roles defined for the active tenant, grouped by module.
                    </CardDescription>
                  </div>
                  {!rolesQuery.isLoading && !rolesQuery.isError ? (
                    <Badge variant="outline" className="tabular-nums">
                      {roles.length} {roles.length === 1 ? "role" : "roles"}
                    </Badge>
                  ) : null}
                </div>
              </CardHeader>
              <CardContent className="space-y-4">
                {rolesQuery.isLoading ? (
                  <div className="space-y-3" aria-label="Loading organization roles">
                    <Skeleton className="h-28 w-full" />
                    <Skeleton className="h-28 w-full" />
                  </div>
                ) : rolesQuery.isError ? (
                  <ErrorState
                    title="Unable to load roles"
                    message={getErrorMessage(rolesQuery.error, "Unable to load roles.")}
                    onRetry={() => void rolesQuery.refetch()}
                  />
                ) : roles.length === 0 ? (
                  <EmptyState
                    title="No organization roles"
                    description="Create a custom role or refresh to load tenant roles."
                    icon={<ShieldCheck className="h-5 w-5" />}
                    className="border-dashed shadow-none"
                  />
                ) : (
                  roles.map((role) => {
                    const groups = groupPermissionCodesByModule(role.permissions);
                    return (
                      <section
                        key={role.id}
                        aria-label={`Role ${role.name}`}
                        className="space-y-3 rounded-lg border border-border bg-surface-subtle/35 p-4"
                      >
                        <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
                          <div className="min-w-0">
                            <p className="truncate text-sm font-semibold text-foreground">
                              {role.name}
                            </p>
                            <p className="truncate font-mono text-xs text-muted-foreground">
                              {role.slug}
                            </p>
                          </div>
                          <div className="flex shrink-0 items-center gap-1.5">
                            <Badge variant="outline" className="tabular-nums">
                              {role.permissions.length} perms
                            </Badge>
                            {role.is_system ? <Badge variant="secondary">System</Badge> : null}
                          </div>
                        </div>

                        {groups.length === 0 ? (
                          <p className="text-xs text-muted-foreground">
                            No permissions assigned.
                          </p>
                        ) : (
                          <div className="space-y-2">
                            {groups.map((group) => {
                              const groupKey = `${role.id}:${group.module}`;
                              const isCollapsed = Boolean(collapsedRoleGroups[groupKey]);
                              const panelId = `role-group-${role.id}-${group.module}`;
                              return (
                                <div
                                  key={group.module}
                                  className="rounded-md border border-border bg-card"
                                >
                                  <button
                                    type="button"
                                    aria-expanded={!isCollapsed}
                                    aria-controls={panelId}
                                    onClick={() => toggleRoleGroup(groupKey)}
                                    className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs font-medium text-foreground transition-colors hover:bg-surface-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                                  >
                                    <span className="flex items-center gap-1.5">
                                      {isCollapsed ? (
                                        <ChevronRight
                                          className="h-3.5 w-3.5 text-muted-foreground"
                                          aria-hidden="true"
                                        />
                                      ) : (
                                        <ChevronDown
                                          className="h-3.5 w-3.5 text-muted-foreground"
                                          aria-hidden="true"
                                        />
                                      )}
                                      <span className="font-mono uppercase tracking-wide">
                                        {group.module}
                                      </span>
                                    </span>
                                    <Badge variant="outline" className="tabular-nums">
                                      {group.codes.length}
                                    </Badge>
                                  </button>
                                  {!isCollapsed ? (
                                    <div
                                      id={panelId}
                                      className="flex flex-wrap gap-1.5 border-t border-border px-3 py-2.5"
                                    >
                                      {group.codes.map((perm) => (
                                        <Badge
                                          key={perm}
                                          variant="outline"
                                          className="font-mono text-[11px]"
                                        >
                                          {perm}
                                        </Badge>
                                      ))}
                                    </div>
                                  ) : null}
                                </div>
                              );
                            })}
                          </div>
                        )}
                      </section>
                    );
                  })
                )}
              </CardContent>
            </Card>

            {canManageRoles ? (
              <Card>
                <CardHeader>
                  <div className="flex items-start justify-between gap-2">
                    <div className="space-y-1">
                      <CardTitle>Create Custom Role</CardTitle>
                      <CardDescription>
                        Select explicit module permissions for this role.
                      </CardDescription>
                    </div>
                    <ShieldPlus
                      className="h-4 w-4 shrink-0 text-muted-foreground"
                      aria-hidden="true"
                    />
                  </div>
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
                        onChange={(e) => {
                          setSlug(e.target.value);
                          setSlugError(null);
                        }}
                        onInvalid={(e) => {
                          e.preventDefault();
                          setSlugError(
                            "Use lowercase letters, numbers, underscores, or hyphens. Start with a letter or digit."
                          );
                        }}
                        placeholder="auditor"
                        pattern={ROLE_SLUG_PATTERN}
                        minLength={2}
                        maxLength={80}
                        aria-invalid={slugError ? true : false}
                        aria-describedby={slugError ? "roleSlugError" : "roleSlugHint"}
                        required
                      />
                      {slugError ? (
                        <p id="roleSlugError" role="alert" className="text-xs text-danger">
                          {slugError}
                        </p>
                      ) : (
                        <p id="roleSlugHint" className="type-supporting">
                          Lowercase letters, numbers, underscores, or hyphens (2–80 chars).
                        </p>
                      )}
                    </div>

                    <div className="space-y-2.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <Label htmlFor="permissionSearch">Permissions</Label>
                        <Badge variant="outline" className="tabular-nums">
                          {selectedPermissions.length} selected
                        </Badge>
                      </div>
                      <SearchField
                        id="permissionSearch"
                        aria-label="Filter permissions"
                        value={permissionSearch}
                        onChange={(e) => setPermissionSearch(e.target.value)}
                        onClear={() => setPermissionSearch("")}
                        placeholder="Filter permissions by code or module..."
                      />

                      <div className="max-h-72 space-y-2 overflow-y-auto rounded-md border border-border bg-surface-subtle/35 p-3">
                        {permissionsQuery.isLoading ? (
                          <div className="space-y-2" aria-label="Loading permissions">
                            <Skeleton className="h-8 w-full" />
                            <Skeleton className="h-8 w-full" />
                          </div>
                        ) : permissionsQuery.isError ? (
                          <ErrorState
                            title="Unable to load permissions"
                            message={getErrorMessage(
                              permissionsQuery.error,
                              "Unable to load permissions."
                            )}
                            onRetry={() => void permissionsQuery.refetch()}
                          />
                        ) : filteredPermissionGroups.length === 0 ? (
                          <EmptyState
                            title="No matching permissions"
                            description="No permissions match the current search filter."
                            action={
                              permissionSearch ? (
                                <Button
                                  type="button"
                                  size="sm"
                                  variant="outline"
                                  onClick={() => setPermissionSearch("")}
                                >
                                  Clear filter
                                </Button>
                              ) : undefined
                            }
                            className="border-dashed py-6 shadow-none"
                          />
                        ) : (
                          filteredPermissionGroups.map((group) => {
                            const isCollapsed =
                              !permissionSearch && Boolean(collapsedFormGroups[group.module]);
                            const panelId = `perm-checklist-${group.module}`;
                            const selectedCount = group.items.filter((item) =>
                              selectedPermissions.includes(item.code)
                            ).length;
                            return (
                              <div
                                key={group.module}
                                className="rounded-md border border-border bg-card"
                              >
                                <button
                                  type="button"
                                  aria-expanded={!isCollapsed}
                                  aria-controls={panelId}
                                  onClick={() => toggleFormGroup(group.module)}
                                  className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs font-medium text-foreground transition-colors hover:bg-surface-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                                >
                                  <span className="flex items-center gap-1.5">
                                    {isCollapsed ? (
                                      <ChevronRight
                                        className="h-3.5 w-3.5 text-muted-foreground"
                                        aria-hidden="true"
                                      />
                                    ) : (
                                      <ChevronDown
                                        className="h-3.5 w-3.5 text-muted-foreground"
                                        aria-hidden="true"
                                      />
                                    )}
                                    <span className="font-mono uppercase tracking-wide">
                                      {group.module}
                                    </span>
                                  </span>
                                  <Badge variant="outline" className="tabular-nums">
                                    {selectedCount}/{group.items.length}
                                  </Badge>
                                </button>
                                {!isCollapsed ? (
                                  <div
                                    id={panelId}
                                    className="space-y-1.5 border-t border-border px-3 py-2.5"
                                  >
                                    {group.items.map((perm) => (
                                      <label
                                        key={perm.id}
                                        className="flex cursor-pointer items-center gap-2 rounded px-1 py-0.5 text-xs hover:bg-surface-hover"
                                      >
                                        <input
                                          type="checkbox"
                                          checked={selectedPermissions.includes(perm.code)}
                                          onChange={() => togglePermission(perm.code)}
                                          className="h-3.5 w-3.5 accent-primary"
                                        />
                                        <span className="font-mono text-foreground">
                                          {perm.code}
                                        </span>
                                      </label>
                                    ))}
                                  </div>
                                ) : null}
                              </div>
                            );
                          })
                        )}
                      </div>
                    </div>

                    <Button type="submit" disabled={createRoleMutation.isPending}>
                      {createRoleMutation.isPending ? "Creating..." : "Create Role"}
                    </Button>
                  </form>
                </CardContent>
              </Card>
            ) : null}
          </div>
        </>
      )}
    </div>
  );
}
