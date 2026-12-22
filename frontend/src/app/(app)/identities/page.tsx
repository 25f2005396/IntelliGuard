"use client";
import { zodResolver } from "@hookform/resolvers/zod";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { REVIEW_OPTIONS, ReviewButtons, ReviewStatus } from "@/components/review";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Cell, Empty, PageHeader, Pagination, Panel, QueryView, Status, Table } from "@/components/ui/display";
import { Field, Filter, FormError, Input, Textarea } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { Identity, Page, Sighting } from "@/types/api";

const day = (iso: string) => iso.slice(0, 10);
const inDays = (days: number) => day(new Date(Date.now() + days * 86_400_000).toISOString());
const schema = z.object({
  name: z.string().trim().min(1, "Enter a name").max(120, "Use at most 120 characters"),
  reference: z.string().trim().max(80, "Use at most 80 characters"),
  consent_note: z.string().trim().min(3, "Say what the person agreed to and where the form is").max(400, "Use at most 400 characters"),
  consent_at: z.string().min(1, "Choose a date"),
  expires_at: z.string().min(1, "Choose a date"),
  consent_given: z.boolean().refine(Boolean, "Enrol only people who have agreed"),
  is_active: z.boolean(),
});
type Values = z.infer<typeof schema>;

function PersonDialog({ person, onClose }: { person?: Identity; onClose: () => void }) {
  const { register, handleSubmit, formState } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      name: person?.name ?? "",
      reference: person?.reference ?? "",
      consent_note: person?.consent_note ?? "",
      consent_at: person ? day(person.consent_at) : inDays(0),
      expires_at: person ? day(person.expires_at) : inDays(365),
      consent_given: !!person,
      is_active: person?.is_active ?? true,
    },
  });
  const { errors } = formState;
  const save = useAction<Values>({
    run: (v) => {
      const body = { ...v, consent_at: `${v.consent_at}T00:00:00Z`, expires_at: `${v.expires_at}T23:59:59Z` };
      return person ? api(`/identities/${person.id}`, { method: "PUT", body }) : api("/identities", { method: "POST", body });
    },
    refresh: ["identities", "audit"],
    success: person ? "Changes saved" : "Person added. Add a portrait next.",
    onSuccess: onClose,
    quiet: true,
  });
  return (
    <Dialog open onClose={onClose} title={person ? "Edit person" : "Enrol a person"}>
      <form method="post" noValidate onSubmit={handleSubmit((v) => save.mutate(v))} className="space-y-4">
        <FormError>{save.error?.message}</FormError>
        <Field label="Name" error={errors.name?.message}>{(p) => <Input {...p} {...register("name")} autoComplete="off" />}</Field>
        <Field label="Reference" hint="Optional, for example a staff number." error={errors.reference?.message}>{(p) => <Input {...p} {...register("reference")} autoComplete="off" />}</Field>
        <Field label="Consent" hint="What the person agreed to, and where the signed form is kept." error={errors.consent_note?.message}>{(p) => <Textarea {...p} {...register("consent_note")} rows={2} />}</Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Agreed on" error={errors.consent_at?.message}>{(p) => <Input {...p} {...register("consent_at")} type="date" />}</Field>
          <Field label="Valid until" hint="Face data is deleted after this day." error={errors.expires_at?.message}>{(p) => <Input {...p} {...register("expires_at")} type="date" />}</Field>
        </div>
        <div>
          <label className="flex items-start gap-2.5">
            <input type="checkbox" {...register("consent_given")} className="mt-0.5 size-4 accent-info" />
            This person freely agreed to face recognition at this site and can withdraw at any time
          </label>
          {errors.consent_given && <p role="alert" className="mt-1.5 text-[13px] text-critical">{errors.consent_given.message}</p>}
        </div>
        <label className="flex items-center gap-2.5">
          <input type="checkbox" {...register("is_active")} className="size-4 accent-info" />
          Recognise this person
        </label>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={save.isPending}>{person ? "Save changes" : "Enrol person"}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function PortraitButton({ person }: { person: Identity }) {
  const input = useRef<HTMLInputElement>(null);
  const add = useAction<File>({ run: (file) => api(`/identities/${person.id}/portraits`, { method: "POST", body: file }), refresh: ["identities", "audit"], success: "Portrait added. The picture itself was not kept." });
  return (
    <>
      <input
        ref={input}
        type="file"
        accept="image/jpeg,image/png"
        aria-label={`Portrait of ${person.name}`}
        className="sr-only"
        tabIndex={-1}
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) add.mutate(file);
          e.target.value = "";
        }}
      />
      <Button aria-label={`Add portrait of ${person.name}`} disabled={add.isPending} onClick={() => input.current?.click()}>{add.isPending ? "Reading…" : "Add portrait"}</Button>
    </>
  );
}

function People() {
  const { can, workspace } = useMe();
  const editable = can("identities.manage");
  const people = useQuery({ queryKey: ["identities", "list"], queryFn: () => api<Identity[]>("/identities") });
  const [now] = useState(() => Date.now());
  const [open, setOpen] = useState<{ edit?: Identity } | null>(null);
  const [removing, setRemoving] = useState<Identity | null>(null);
  const remove = useAction<Identity>({ run: (p) => api(`/identities/${p.id}`, { method: "DELETE" }), refresh: ["identities", "audit"], success: "Person removed", onSuccess: () => setRemoving(null) });
  const add = editable && <Button variant="primary" onClick={() => setOpen({})}>Enrol a person</Button>;
  return (
    <Panel title="People" actions={people.data?.length ? add : undefined}>
      <QueryView query={people}>
        {(items) =>
          items.length ? (
            <Table head={["Name", "Status", "Portraits", "Consent until", ""]}>
              {items.map((person) => {
                const expired = Date.parse(person.expires_at) <= now;
                const [tone, text] = expired ? ["off", "Consent ran out"] as const : !person.is_active ? ["off", "Paused"] as const : person.portraits ? ["ok", "Recognised"] as const : ["info", "Needs a portrait"] as const;
                return (
                  <tr key={person.id}>
                    <Cell className="font-medium">{person.name}<span className="block text-[13px] font-normal text-muted">{person.reference}</span></Cell>
                    <Cell><Status tone={tone}>{text}</Status></Cell>
                    <Cell className="tabular-nums">{person.portraits}</Cell>
                    <Cell className="whitespace-nowrap font-mono text-[13px] text-muted">{formatDateTime(person.expires_at, workspace.timezone)}</Cell>
                    <Cell>
                      {editable && (
                        <div className="flex flex-wrap justify-end gap-2">
                          <PortraitButton person={person} />
                          <Button aria-label={`Edit ${person.name}`} onClick={() => setOpen({ edit: person })}>Edit</Button>
                          <Button aria-label={`Remove ${person.name}`} onClick={() => setRemoving(person)} className="text-critical">Remove</Button>
                        </div>
                      )}
                    </Cell>
                  </tr>
                );
              })}
            </Table>
          ) : (
            <Empty title="Nobody is enrolled" action={add}>Everything else works without this. Enrol only people who have agreed.</Empty>
          )
        }
      </QueryView>
      {open && <PersonDialog person={open.edit} onClose={() => setOpen(null)} />}
      <ConfirmDialog
        open={!!removing}
        title={`Remove ${removing?.name}?`}
        description="Deletes the person, the face data and every sighting. This cannot be undone."
        confirm="Remove person"
        busy={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing)}
        onClose={() => setRemoving(null)}
      />
    </Panel>
  );
}

function Sightings() {
  const { workspace } = useMe();
  const [filters, setFilters] = useState({ status: "", page: 1 });
  const query = useQuery({
    queryKey: ["identities", "sightings", filters],
    queryFn: () => api<Page<Sighting>>("/identity-sightings", { query: { ...filters, page_size: 10 } }),
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  });
  return (
    <Panel title="Possible sightings" actions={<Filter label="Filter by review" value={filters.status} options={REVIEW_OPTIONS} onChange={(status) => setFilters({ status, page: 1 })} className="h-8 text-[13px]" />}>
      <QueryView query={query}>
        {(page) =>
          page.items.length ? (
            <>
              <Table head={["Person", "Camera", "Time", "Similarity", "Review", ""]}>
                {page.items.map((s) => (
                  <tr key={s.id}>
                    <Cell className="font-medium">{s.identity_name}</Cell>
                    <Cell>{s.camera_name}<span className="block text-[13px] text-muted">person {s.track_number}</span></Cell>
                    <Cell className="whitespace-nowrap font-mono text-[13px] text-muted">{formatDateTime(s.seen_at, workspace.timezone)}</Cell>
                    <Cell className="tabular-nums">{Math.round(s.similarity * 100)}%</Cell>
                    <Cell><ReviewStatus value={s.status} by={s.reviewed_by} /></Cell>
                    <Cell>
                      <ReviewButtons value={s.status} what={s.identity_name} refresh="identities" save={(status) => api(`/identity-sightings/${s.id}/review`, { method: "PUT", body: { status } })} />
                    </Cell>
                  </tr>
                ))}
              </Table>
              <Pagination page={page.page} pageSize={page.page_size} total={page.total} onChange={(p) => setFilters((f) => ({ ...f, page: p }))} />
            </>
          ) : (
            <Empty title={filters.status ? "No matching sightings" : "No sightings yet"}>Face recognition is optional. It must be on in System Settings and for the camera.</Empty>
          )
        }
      </QueryView>
    </Panel>
  );
}

export default function IdentitiesPage() {
  return (
    <>
      <title>Enrolled People · IntelliGuard X</title>
      <PageHeader title="Enrolled People" description="People who agreed to be recognised. Faces of everyone else are not stored or listed. A match is a suggestion and never raises an alert." />
      <div className="space-y-4">
        <People />
        <Sightings />
      </div>
    </>
  );
}
