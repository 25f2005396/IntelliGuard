"use client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Ellipsis, Plus } from "lucide-react";
import { DropdownMenu } from "radix-ui";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Cell, Empty, PageHeader, Pagination, Panel, QueryView, Status, Table } from "@/components/ui/display";
import { Input, Select } from "@/components/ui/form";
import { PasswordLinkDialog, UserFormDialog } from "@/components/user-dialogs";
import { useAction } from "@/hooks/use-action";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { Page, PasswordLink, Role, User } from "@/types/api";

type Open =
  | { kind: "create" }
  | { kind: "edit" | "deactivate" | "reset" | "revoke"; user: User }
  | { kind: "link"; link: PasswordLink }
  | null;

function UserStatus({ user }: { user: User }) {
  if (!user.is_active) return <Status tone="off">Deactivated</Status>;
  if (user.is_pending) return <Status tone="info">Password not set</Status>;
  return <Status tone="ok">Active</Status>;
}

export default function UsersPage() {
  const { can, user: self, workspace } = useMe();
  const manage = can("users.manage");
  const [filters, setFilters] = useState({ search: "", role_id: "", is_active: "", page: 1 });
  const [open, setOpen] = useState<Open>(null);
  const close = () => setOpen(null);
  const change = (patch: Partial<typeof filters>) => setFilters((f) => ({ ...f, page: 1, ...patch }));

  const users = useQuery({
    queryKey: ["users", filters],
    queryFn: () => api<Page<User>>("/users", { query: filters }),
    placeholderData: keepPreviousData,
  });
  const roles = useQuery({ queryKey: ["roles"], queryFn: () => api<Role[]>("/roles") });

  const setActive = useAction<{ user: User; active: boolean }>({
    run: ({ user, active }) => api(`/users/${user.id}`, { method: "PATCH", body: { is_active: active } }),
    refresh: ["users", "audit"],
    success: "User updated",
    onSuccess: close,
  });
  const reset = useAction<User, PasswordLink>({
    run: (user) => api(`/users/${user.id}/password-link`, { method: "POST" }),
    refresh: ["audit"],
    onSuccess: (link) => setOpen({ kind: "link", link }),
  });
  const revoke = useAction<User>({
    run: (user) => api(`/users/${user.id}/revoke-sessions`, { method: "POST" }),
    refresh: ["audit"],
    success: "Signed out everywhere",
    onSuccess: close,
  });

  const item = "rounded-sm px-2 py-1.5 outline-none data-highlighted:bg-line";
  return (
    <>
      <title>Users · IntelliGuard X</title>
      <PageHeader
        title="Users"
        actions={
          manage && (
            <Button variant="primary" disabled={!roles.data} onClick={() => setOpen({ kind: "create" })}>
              <Plus aria-hidden /> Add user
            </Button>
          )
        }
      />
      <Panel>
        <div className="flex flex-wrap gap-2 border-b border-line p-3">
          <Input type="search" aria-label="Search users" placeholder="Name, username or email" value={filters.search} onChange={(e) => change({ search: e.target.value })} className="w-64" />
          <Select aria-label="Filter by role" value={filters.role_id} onChange={(e) => change({ role_id: e.target.value })} className="w-52">
            <option value="">All roles</option>
            {roles.data?.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
          </Select>
          <Select aria-label="Filter by status" value={filters.is_active} onChange={(e) => change({ is_active: e.target.value })} className="w-40">
            <option value="">Any status</option>
            <option value="true">Active</option>
            <option value="false">Deactivated</option>
          </Select>
        </div>
        <QueryView query={users} rows={6}>
          {(page) => (
            <>
              {page.items.length === 0 ? (
                <Empty title="No users match these filters" />
              ) : (
                <Table head={["User", "Role", "Status", "Last sign-in", ...(manage ? [<span key="a" className="sr-only">Actions</span>] : [])]}>
                  {page.items.map((user) => (
                    <tr key={user.id}>
                      <Cell>
                        <p className="font-medium">{user.full_name}</p>
                        <p className="text-[13px] text-muted">{user.username}, {user.email}</p>
                      </Cell>
                      <Cell className="whitespace-nowrap">{user.role.name}</Cell>
                      <Cell><UserStatus user={user} /></Cell>
                      <Cell className="whitespace-nowrap font-mono text-[13px] text-muted">{formatDateTime(user.last_login_at, workspace.timezone)}</Cell>
                      {manage && (
                        <Cell className="text-right">
                          <DropdownMenu.Root>
                            <DropdownMenu.Trigger asChild>
                              <Button variant="ghost" size="icon" aria-label={`Actions for ${user.full_name}`}><Ellipsis /></Button>
                            </DropdownMenu.Trigger>
                            <DropdownMenu.Portal>
                              <DropdownMenu.Content align="end" className="z-30 w-52 rounded-md border border-line-strong/60 bg-raised p-1 shadow-xl">
                                <DropdownMenu.Item className={item} onSelect={() => setOpen({ kind: "edit", user })}>Edit</DropdownMenu.Item>
                                {user.is_active && (
                                  <>
                                    <DropdownMenu.Item className={item} onSelect={() => setOpen({ kind: "reset", user })}>Create password link</DropdownMenu.Item>
                                    <DropdownMenu.Item className={item} onSelect={() => setOpen({ kind: "revoke", user })}>Sign out everywhere</DropdownMenu.Item>
                                  </>
                                )}
                                {user.id !== self.id &&
                                  (user.is_active ? (
                                    <DropdownMenu.Item className={`${item} text-critical`} onSelect={() => setOpen({ kind: "deactivate", user })}>Deactivate</DropdownMenu.Item>
                                  ) : (
                                    <DropdownMenu.Item className={item} onSelect={() => setActive.mutate({ user, active: true })}>Reactivate</DropdownMenu.Item>
                                  ))}
                              </DropdownMenu.Content>
                            </DropdownMenu.Portal>
                          </DropdownMenu.Root>
                        </Cell>
                      )}
                    </tr>
                  ))}
                </Table>
              )}
              <Pagination page={page.page} pageSize={page.page_size} total={page.total} onChange={(p) => change({ page: p })} />
            </>
          )}
        </QueryView>
      </Panel>

      {(open?.kind === "create" || open?.kind === "edit") && roles.data && (
        <UserFormDialog
          user={open.kind === "edit" ? open.user : undefined}
          roles={roles.data}
          onClose={close}
          onCreated={(link) => setOpen({ kind: "link", link })}
        />
      )}
      {open?.kind === "link" && <PasswordLinkDialog link={open.link} onClose={close} />}
      {open?.kind === "deactivate" && (
        <ConfirmDialog
          open
          title={`Deactivate ${open.user.full_name}?`}
          description="They will be signed out immediately and cannot sign in until reactivated."
          confirm="Deactivate"
          busy={setActive.isPending}
          onConfirm={() => setActive.mutate({ user: open.user, active: false })}
          onClose={close}
        />
      )}
      {open?.kind === "reset" && (
        <ConfirmDialog
          open
          title={`Create a password link for ${open.user.full_name}?`}
          description="Any earlier link stops working. Their current password keeps working until the new link is used."
          confirm="Create link"
          safe
          busy={reset.isPending}
          onConfirm={() => reset.mutate(open.user)}
          onClose={close}
        />
      )}
      {open?.kind === "revoke" && (
        <ConfirmDialog
          open
          title={`Sign ${open.user.full_name} out everywhere?`}
          description={open.user.id === self.id ? "This includes the session you are using now." : "They can sign in again with their password."}
          confirm="Sign out everywhere"
          busy={revoke.isPending}
          onConfirm={() => revoke.mutate(open.user)}
          onClose={close}
        />
      )}
    </>
  );
}
