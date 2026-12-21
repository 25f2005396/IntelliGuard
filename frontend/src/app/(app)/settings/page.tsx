"use client";
import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { PageHeader, Panel, QueryView } from "@/components/ui/display";
import { Field, FormError, Input, Select } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import type { Workspace } from "@/types/api";

const schema = z.object({
  organization_name: z.string().trim().min(1, "Enter a name").max(80, "Use at most 80 characters"),
  timezone: z.string(),
});

function SettingsForm({ initial, timezones, editable }: { initial: Workspace; timezones: string[]; editable: boolean }) {
  const { register, handleSubmit, formState, reset } = useForm({ resolver: zodResolver(schema), defaultValues: initial });
  const save = useAction<Workspace, Workspace>({
    run: (body) => api("/settings", { method: "PATCH", body }),
    refresh: ["settings", "me", "audit"],
    success: "Settings saved",
    onSuccess: (saved) => reset(saved),
    quiet: true,
  });
  return (
    <form method="post" onSubmit={handleSubmit((v) => save.mutate(v))} noValidate>
      <fieldset disabled={!editable} className="max-w-md space-y-4 p-4">
        <FormError>{save.error?.message}</FormError>
        <Field label="Organization name" hint="Shown at the top of every page." error={formState.errors.organization_name?.message}>
          {(p) => <Input {...p} {...register("organization_name")} />}
        </Field>
        <Field label="Timezone" hint="Used for every time shown, for all users.">
          {(p) => (
            <Select {...p} {...register("timezone")}>
              {timezones.map((zone) => (
                <option key={zone}>{zone}</option>
              ))}
            </Select>
          )}
        </Field>
        {editable && (
          <Button type="submit" variant="primary" disabled={!formState.isDirty || save.isPending}>
            Save settings
          </Button>
        )}
      </fieldset>
    </form>
  );
}

export default function SettingsPage() {
  const { can } = useMe();
  const editable = can("settings.manage");
  const query = useQuery({
    queryKey: ["settings"],
    queryFn: async () => {
      const [settings, timezones] = await Promise.all([api<Workspace>("/settings"), api<string[]>("/settings/timezones")]);
      return { settings, timezones };
    },
  });
  return (
    <>
      <title>System Settings · IntelliGuard X</title>
      <PageHeader title="System Settings" description={editable ? undefined : "Your role can view these settings but not change them."} />
      <Panel title="Organization">
        <QueryView query={query}>{(data) => <SettingsForm initial={data.settings} timezones={data.timezones} editable={editable} />}</QueryView>
      </Panel>
    </>
  );
}
