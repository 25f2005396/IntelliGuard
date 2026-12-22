"use client";
import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Facts, PageHeader, Panel, QueryView } from "@/components/ui/display";
import { Field, FormError, Input, Select } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { describeDevice, formatDateTime } from "@/lib/format";
import { newPassword } from "@/lib/password";
import { useNotify } from "@/store/notify";
import { useToasts } from "@/store/toasts";
import type { Session, Severity } from "@/types/api";

const schema = z
  .object({ current: z.string().min(1, "Enter your current password"), password: newPassword, repeat: z.string() })
  .refine((v) => v.password === v.repeat, { path: ["repeat"], message: "The passwords do not match" });

function PasswordForm() {
  const { register, handleSubmit, formState, reset } = useForm({ resolver: zodResolver(schema) });
  const change = useAction<z.infer<typeof schema>>({
    run: (v) => api("/auth/change-password", { method: "POST", body: { current_password: v.current, new_password: v.password } }),
    refresh: ["sessions"],
    success: "Password changed. Your other sessions were signed out.",
    onSuccess: () => reset(),
    quiet: true,
  });
  const { errors } = formState;
  return (
    <form method="post" onSubmit={handleSubmit((v) => change.mutate(v))} noValidate className="space-y-4 p-4">
      <FormError>{change.error?.message}</FormError>
      <Field label="Current password" error={errors.current?.message}>
        {(p) => <Input {...p} {...register("current")} type="password" autoComplete="current-password" />}
      </Field>
      <Field label="New password" hint="At least 12 characters." error={errors.password?.message}>
        {(p) => <Input {...p} {...register("password")} type="password" autoComplete="new-password" />}
      </Field>
      <Field label="Repeat new password" error={errors.repeat?.message}>
        {(p) => <Input {...p} {...register("repeat")} type="password" autoComplete="new-password" />}
      </Field>
      <Button type="submit" variant="primary" disabled={change.isPending}>Change password</Button>
    </form>
  );
}

function Notifications() {
  const me = useMe();
  const { enabled, setEnabled } = useNotify();
  const show = useToasts((s) => s.show);
  const email = useAction<Severity | null>({
    run: (email_alerts_from) => api("/auth/preferences", { method: "PUT", body: { email_alerts_from } }),
    refresh: ["me"],
    success: "Email alerts changed",
  });
  const supported = typeof window !== "undefined" && "Notification" in window;
  const blocked = supported && Notification.permission === "denied";
  const toggle = async (wanted: boolean) => {
    if (wanted && (await Notification.requestPermission()) !== "granted")
      return show("This browser blocks notifications from this site. Allow them in the site settings of the browser.", "critical");
    setEnabled(wanted);
  };
  return (
    <div className="space-y-4 p-4">
      <label className="flex items-start gap-2.5">
        <input type="checkbox" checked={enabled && supported && !blocked} disabled={!supported} onChange={(e) => toggle(e.target.checked)} className="mt-0.5 size-4 accent-info" />
        <span>
          Notifications in this browser
          <span className="block text-[13px] text-muted">
            {supported ? "Shown for new alerts while a tab of this site is open." : "This browser needs a secure (HTTPS) address for notifications."}
          </span>
        </span>
      </label>
      <Field label="Alerts by email" hint={me.email_available ? `Sent to ${me.user.email}, without pictures.` : "This server is not set up to send email."}>
        {(p) => (
          <Select {...p} value={me.email_alerts_from ?? ""} disabled={!me.email_available || email.isPending} onChange={(e) => email.mutate((e.target.value || null) as Severity | null)}>
            <option value="">Off</option>
            <option value="critical">Critical only</option>
            <option value="high">High and critical</option>
            <option value="medium">Medium and above</option>
            <option value="low">All alerts</option>
          </Select>
        )}
      </Field>
    </div>
  );
}

export default function AccountPage() {
  const { user, workspace, can } = useMe();
  const sessions = useQuery({ queryKey: ["sessions"], queryFn: () => api<Session[]>("/auth/sessions") });
  const end = useAction<string>({
    run: (id) => api(`/auth/sessions/${id}`, { method: "DELETE" }),
    refresh: ["sessions"],
    success: "Session ended",
  });
  return (
    <>
      <title>Your account · IntelliGuard X</title>
      <PageHeader title="Your account" />
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <div className="space-y-4">
          <Panel title="Profile">
            <div className="p-4">
              <Facts items={[["Name", user.full_name], ["Username", user.username], ["Email", user.email], ["Role", user.role.name]]} />
            </div>
          </Panel>
          {can("incidents.view") && <Panel title="Notifications"><Notifications /></Panel>}
          <Panel title="Where you are signed in">
            <QueryView query={sessions} rows={2}>
              {(items) => (
                <ul className="divide-y divide-line">
                  {items.map((s) => (
                    <li key={s.id} className="flex items-center justify-between gap-4 px-4 py-3">
                      <div>
                        <p>{describeDevice(s.user_agent)}</p>
                        <p className="text-[13px] text-muted">
                          {s.ip_address}, last active {formatDateTime(s.updated_at, workspace.timezone)}
                        </p>
                      </div>
                      {s.is_current ? (
                        <span className="text-[13px] text-muted">This session</span>
                      ) : (
                        <Button disabled={end.isPending} onClick={() => end.mutate(s.id)}>End session</Button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </QueryView>
          </Panel>
        </div>
        <Panel title="Change password">
          <PasswordForm />
        </Panel>
      </div>
    </>
  );
}
