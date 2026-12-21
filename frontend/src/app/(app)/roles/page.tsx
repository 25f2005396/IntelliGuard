"use client";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { PageHeader, Panel, QueryView } from "@/components/ui/display";
import { useAction } from "@/hooks/use-action";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import type { Permission, Role } from "@/types/api";

function RoleCard({ role, permissions }: { role: Role; permissions: Permission[] }) {
  const { can } = useMe();
  const granted = role.permissions.map((p) => p.key);
  const [draft, setDraft] = useState<string[] | null>(null);
  const selected = draft ?? granted;
  const isFixed = role.key === "super_admin";
  const editable = can("roles.manage") && !isFixed;
  const changed = selected.length !== granted.length || selected.some((key) => !granted.includes(key));
  const save = useAction({
    run: () => api(`/roles/${role.id}/permissions`, { method: "PUT", body: { permissions: selected } }),
    refresh: ["roles", "me", "audit"],
    success: `${role.name} permissions saved`,
    onSuccess: () => setDraft(null),
  });
  const toggle = (key: string) =>
    setDraft(selected.includes(key) ? selected.filter((k) => k !== key) : [...selected, key]);

  return (
    <Panel
      title={role.name}
      actions={<span className="text-[13px] text-muted">{role.user_count === 1 ? "1 user" : `${role.user_count} users`}</span>}
    >
      <fieldset disabled={!editable} className="p-4">
        <legend className="sr-only">{role.name} permissions</legend>
        <p className="mb-3 text-muted">
          {role.description}
          {isFixed && " This role cannot be changed."}
        </p>
        <div className="grid gap-x-6 gap-y-2 sm:grid-cols-2">
          {permissions.map(({ key, description }) => (
            <label key={key} className="flex items-start gap-2.5">
              <input type="checkbox" checked={selected.includes(key)} onChange={() => toggle(key)} className="mt-0.5 size-4 shrink-0 accent-info" />
              <span className={selected.includes(key) ? "" : "text-muted"}>{description}</span>
            </label>
          ))}
        </div>
        {editable && changed && (
          <div className="mt-4 flex gap-2">
            <Button variant="primary" disabled={save.isPending} onClick={() => save.mutate()}>Save permissions</Button>
            <Button onClick={() => setDraft(null)}>Discard changes</Button>
          </div>
        )}
      </fieldset>
    </Panel>
  );
}

export default function RolesPage() {
  const query = useQuery({
    queryKey: ["roles", "with-permissions"],
    queryFn: async () => {
      const [roles, permissions] = await Promise.all([api<Role[]>("/roles"), api<Permission[]>("/permissions")]);
      return { roles, permissions };
    },
  });
  return (
    <>
      <title>Roles · IntelliGuard X</title>
      <PageHeader title="Roles" description="What each role can do. Changes apply immediately to everyone who has the role." />
      <QueryView query={query}>
        {({ roles, permissions }) => (
          <div className="grid items-start gap-4 xl:grid-cols-2">
            {roles.map((role) => (
              <RoleCard key={role.id} role={role} permissions={permissions} />
            ))}
          </div>
        )}
      </QueryView>
    </>
  );
}
