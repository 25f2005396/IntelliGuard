"use client";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, FormError, Input, Select } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useMe } from "@/hooks/use-me";
import { api, ApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useToasts } from "@/store/toasts";
import type { PasswordLink, Role, User } from "@/types/api";

const schema = z.object({
  full_name: z.string().trim().min(1, "Enter a name").max(120, "Use at most 120 characters"),
  email: z.email("Enter a valid email address"),
  username: z
    .string()
    .trim()
    .regex(/^[a-z0-9][a-z0-9._-]{2,31}$/i, "Use 3 to 32 letters, numbers, dots, dashes or underscores"),
  role_id: z.string().min(1, "Choose a role"),
});
type Values = z.infer<typeof schema>;

/** Creates a user, or edits one when `user` is given. Mount it only while it is open. */
export function UserFormDialog({ user, roles, onClose, onCreated }: {
  user?: User;
  roles: Role[];
  onClose: () => void;
  onCreated: (link: PasswordLink) => void;
}) {
  const me = useMe();
  const { register, handleSubmit, formState, setError } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: user ? { ...user, role_id: user.role.id } : { role_id: "" },
  });
  const save = useAction<Values, { password_link?: PasswordLink }>({
    run: ({ username, ...rest }) =>
      user
        ? api(`/users/${user.id}`, { method: "PATCH", body: rest })
        : api("/users", { method: "POST", body: { username, ...rest } }),
    refresh: ["users", "roles", "me", "audit"],
    success: user ? "User updated" : undefined,
    onSuccess: ({ password_link }) => (password_link ? onCreated(password_link) : onClose()),
    quiet: true,
  });
  const submit = handleSubmit((values) =>
    save.mutate(values, {
      onError: (error) => {
        if (!(error instanceof ApiError)) return;
        for (const { field, message } of error.fieldErrors)
          if (field in schema.shape) setError(field as keyof Values, { message });
      },
    }),
  );
  const { errors } = formState;
  return (
    <Dialog
      open
      onClose={onClose}
      title={user ? "Edit user" : "Add user"}
      description={user ? undefined : "You will get a one-time link to pass on, so they can set their own password."}
    >
      <form method="post" onSubmit={submit} noValidate className="space-y-4">
        <FormError>{Object.keys(errors).length ? null : save.error?.message}</FormError>
        <Field label="Full name" error={errors.full_name?.message}>
          {(p) => <Input {...p} {...register("full_name")} autoComplete="off" />}
        </Field>
        <Field label="Email" error={errors.email?.message}>
          {(p) => <Input {...p} {...register("email")} type="email" autoComplete="off" />}
        </Field>
        {!user && (
          <Field label="Username" hint="This cannot be changed later." error={errors.username?.message}>
            {(p) => <Input {...p} {...register("username")} autoComplete="off" autoCapitalize="none" />}
          </Field>
        )}
        {/* Nobody can change their own role, so the field is left out. */}
        {user?.id !== me.user.id && (
          <Field label="Role" error={errors.role_id?.message}>
            {(p) => (
              <Select {...p} {...register("role_id")}>
                {!user && <option value="">Choose a role</option>}
                {roles.map((role) => (
                  <option key={role.id} value={role.id}>{role.name}</option>
                ))}
              </Select>
            )}
          </Field>
        )}
        <div className="flex justify-end gap-2 pt-1">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={save.isPending}>{user ? "Save changes" : "Add user"}</Button>
        </div>
      </form>
    </Dialog>
  );
}

export function PasswordLinkDialog({ link, onClose }: { link: PasswordLink; onClose: () => void }) {
  const { workspace } = useMe();
  const show = useToasts((s) => s.show);
  const url = `${window.location.origin}/set-password#token=${link.token}`;
  const copy = () =>
    navigator.clipboard.writeText(url).then(
      () => show("Link copied"),
      () => show("Copying was blocked. Select the link and copy it.", "critical"),
    );
  return (
    <Dialog
      open
      onClose={onClose}
      title="Password link"
      description={`Send this to the user privately. It works once, expires ${formatDateTime(link.expires_at, workspace.timezone)}, and is not shown again.`}
    >
      <Field label="One-time link">
        {(p) => <Input {...p} readOnly value={url} onFocus={(e) => e.target.select()} className="font-mono text-[13px]" />}
      </Field>
      <div className="mt-4 flex justify-end gap-2">
        <Button onClick={onClose}>Done</Button>
        <Button variant="primary" onClick={copy}>Copy link</Button>
      </div>
    </Dialog>
  );
}
