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
import { createBranch, createOrganization, listBranches } from "@/services/platform";

const slugPattern = "[a-z0-9][a-z0-9\\-]*";
const slugErrorMessage = "Use 2 to 100 lowercase letters, digits, or hyphens. Start with a letter or digit.";

export default function OrganizationsSettingsPage() {
  const queryClient = useQueryClient();
  const { context, hasPermission } = useAuth();
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [invalidSlug, setInvalidSlug] = useState(false);
  const [industry, setIndustry] = useState("");
  const [branchCode, setBranchCode] = useState("");
  const [branchName, setBranchName] = useState("");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const canReadBranches = hasPermission("organizations:branches:read");
  const canManageBranches = hasPermission("organizations:branches:manage");

  const branchesQuery = useQuery({
    queryKey: ["organizations", "branches", context?.active_organization?.id],
    queryFn: listBranches,
    enabled: Boolean(context?.active_organization?.id && canReadBranches),
  });

  const createOrgMutation = useMutation({
    mutationFn: createOrganization,
    onSuccess: async () => {
      setName("");
      setSlug("");
      setIndustry("");
      setErrorMessage(null);
      await queryClient.invalidateQueries({ queryKey: AUTH_QUERY_KEY });
      await queryClient.invalidateQueries({ queryKey: ["organizations", "branches"] });
    },
    onError: (err) => {
      setErrorMessage(
        err instanceof ApiClientError ? err.message : "Failed to create organization."
      );
    },
  });

  const createBranchMutation = useMutation({
    mutationFn: createBranch,
    onSuccess: async () => {
      setBranchCode("");
      setBranchName("");
      setErrorMessage(null);
      await queryClient.invalidateQueries({ queryKey: ["organizations", "branches"] });
    },
    onError: (err) => {
      setErrorMessage(err instanceof ApiClientError ? err.message : "Failed to create branch.");
    },
  });

  function handleCreateOrg(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (slug.length < 2 || slug.length > 100 || !new RegExp(`^${slugPattern}$`).test(slug)) {
      setInvalidSlug(true);
      return;
    }
    createOrgMutation.mutate({
      name,
      slug,
      industry: industry || null,
    });
  }

  function handleCreateBranch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    createBranchMutation.mutate({
      code: branchCode,
      name: branchName,
    });
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Organizations & Branches"
        description="Create tenant workspaces and manage branches in your active organization."
      />

      {errorMessage ? (
        <p className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
          {errorMessage}
        </p>
      ) : null}

      <div className="grid min-w-0 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Create Organization</CardTitle>
            <CardDescription>
              Provisions a tenant with isolated RLS context, default settings, HQ branch, and RBAC roles.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleCreateOrg} className="space-y-4">
              <div className="space-y-2">
                <Label htmlFor="orgName">Organization Name</Label>
                <Input
                  id="orgName"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Acme Manufacturing"
                  required
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="orgSlug">Slug</Label>
                <Input
                  id="orgSlug"
                  value={slug}
                  onChange={(e) => {
                    setSlug(e.target.value);
                    setInvalidSlug(false);
                  }}
                  onInvalid={() => setInvalidSlug(true)}
                  placeholder="acme-manufacturing"
                  pattern={slugPattern}
                  minLength={2}
                  maxLength={100}
                  aria-invalid={invalidSlug}
                  aria-describedby={invalidSlug ? "orgSlugError" : undefined}
                  required
                />
                {invalidSlug && (
                  <p id="orgSlugError" className="text-sm text-destructive" role="alert">
                    {slugErrorMessage}
                  </p>
                )}
              </div>
              <div className="space-y-2">
                <Label htmlFor="orgIndustry">Industry (optional)</Label>
                <Input
                  id="orgIndustry"
                  value={industry}
                  onChange={(e) => setIndustry(e.target.value)}
                  placeholder="Manufacturing"
                />
              </div>
              <Button type="submit" disabled={createOrgMutation.isPending}>
                {createOrgMutation.isPending ? "Creating..." : "Create Organization"}
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Your Memberships</CardTitle>
            <CardDescription>Organizations linked to your global account.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {(context?.organizations ?? []).length === 0 ? (
              <p className="text-sm text-muted-foreground">
                No active organization memberships yet. Create an organization or accept an invitation.
              </p>
            ) : (
              context?.organizations.map((org) => (
                <div
                  key={org.id}
                  className="flex flex-wrap items-start justify-between gap-2 rounded-md border p-3 text-sm"
                >
                  <div className="min-w-0 break-words">
                    <p className="font-medium">{org.name}</p>
                    <p className="text-xs text-muted-foreground">{org.slug}</p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge variant="outline">{org.status}</Badge>
                    {context.active_organization?.id === org.id ? (
                      <Badge variant="success">Active</Badge>
                    ) : null}
                  </div>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>

      {context?.active_organization && canReadBranches ? (
        <Card>
          <CardHeader>
            <CardTitle>Branches ({context.active_organization.name})</CardTitle>
            <CardDescription>Locations belonging to the active tenant.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid gap-3 md:grid-cols-2">
              {(branchesQuery.data?.items ?? []).map((branch) => (
                <div
                  key={branch.id}
                  className="flex flex-wrap items-start justify-between gap-2 rounded-md border p-3 text-sm"
                >
                  <div className="min-w-0 break-words">
                    <p className="font-medium">{branch.name}</p>
                    <p className="text-xs text-muted-foreground">Code: {branch.code}</p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {branch.is_headquarters ? <Badge variant="secondary">HQ</Badge> : null}
                    <Badge variant={branch.is_active ? "success" : "outline"}>
                      {branch.is_active ? "Active" : "Inactive"}
                    </Badge>
                  </div>
                </div>
              ))}
            </div>

            {canManageBranches ? (
              <form
                onSubmit={handleCreateBranch}
                className="grid gap-3 border-t pt-4 sm:grid-cols-2 sm:items-end lg:grid-cols-3 [&>div]:min-w-0"
              >
                <div className="space-y-1.5">
                  <Label htmlFor="branchCode">Branch Code</Label>
                  <Input
                    id="branchCode"
                    value={branchCode}
                    onChange={(e) => setBranchCode(e.target.value)}
                    placeholder="WEST-01"
                    required
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="branchName">Branch Name</Label>
                  <Input
                    id="branchName"
                    value={branchName}
                    onChange={(e) => setBranchName(e.target.value)}
                    placeholder="West Coast Hub"
                    required
                  />
                </div>
                <Button type="submit" disabled={createBranchMutation.isPending}>
                  Add Branch
                </Button>
              </form>
            ) : null}
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
