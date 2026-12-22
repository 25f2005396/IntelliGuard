"use client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { useState } from "react";
import { ProtectedImage } from "@/components/protected-image";
import { REVIEW_OPTIONS, ReviewButtons, ReviewStatus } from "@/components/review";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Empty, PageHeader, Pagination, Panel, QueryView } from "@/components/ui/display";
import { Field, Filter, FormError, Input, Select } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useAllCameras } from "@/hooks/use-cameras";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { formatDateTime, formatSeconds } from "@/lib/format";
import type { Camera, CameraLink, Movement, Page } from "@/types/api";

function LinkDialog({ link, cameras, onClose }: { link?: CameraLink; cameras: Camera[]; onClose: () => void }) {
  const [form, setForm] = useState({
    from_camera_id: link?.from_camera_id ?? cameras[0]!.id,
    to_camera_id: link?.to_camera_id ?? cameras[1]!.id,
    min_seconds: String(link?.min_seconds ?? 0),
    max_seconds: String(link?.max_seconds ?? 60),
    both_ways: link?.both_ways ?? true,
  });
  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));
  const save = useAction({
    run: () => {
      const body = { ...form, min_seconds: Number(form.min_seconds), max_seconds: Number(form.max_seconds) };
      return link ? api(`/camera-links/${link.id}`, { method: "PUT", body }) : api("/camera-links", { method: "POST", body });
    },
    refresh: ["movements", "audit"],
    success: "Link saved",
    onSuccess: onClose,
    quiet: true,
  });
  const problem =
    form.from_camera_id === form.to_camera_id ? "Choose two different cameras."
    : !(Number(form.max_seconds) > Number(form.min_seconds)) ? "The longest time must be more than the shortest."
    : null;
  const names = cameras.map((c) => <option key={c.id} value={c.id}>{c.name}</option>);
  return (
    <Dialog open onClose={onClose} title={link ? "Edit link" : "Link cameras"} description="How long people need to walk from one picture to the other. Zero means that the pictures touch or overlap.">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!problem) save.mutate();
        }}
      >
        <FormError>{save.error?.message}</FormError>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="From">{(p) => <Select {...p} value={form.from_camera_id} onChange={(e) => set({ from_camera_id: e.target.value })}>{names}</Select>}</Field>
          <Field label="To">{(p) => <Select {...p} value={form.to_camera_id} onChange={(e) => set({ to_camera_id: e.target.value })}>{names}</Select>}</Field>
          <Field label="Shortest time, seconds">{(p) => <Input {...p} type="number" min={0} max={3600} value={form.min_seconds} onChange={(e) => set({ min_seconds: e.target.value })} />}</Field>
          <Field label="Longest time, seconds">{(p) => <Input {...p} type="number" min={1} max={7200} value={form.max_seconds} onChange={(e) => set({ max_seconds: e.target.value })} />}</Field>
        </div>
        <label className="flex items-center gap-2.5">
          <input type="checkbox" checked={form.both_ways} onChange={(e) => set({ both_ways: e.target.checked })} className="size-4 accent-info" />
          Also in the other direction
        </label>
        {problem && <p role="status" className="text-[13px] text-medium">{problem}</p>}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={!!problem || save.isPending}>Save link</Button>
        </div>
      </form>
    </Dialog>
  );
}

function Links({ cameras }: { cameras: Camera[] }) {
  const { can } = useMe();
  const editable = can("cameras.manage");
  const links = useQuery({ queryKey: ["movements", "links"], queryFn: () => api<CameraLink[]>("/camera-links") });
  const [open, setOpen] = useState<{ edit?: CameraLink } | null>(null);
  const remove = useAction<CameraLink>({ run: (link) => api(`/camera-links/${link.id}`, { method: "DELETE" }), refresh: ["movements", "audit"], success: "Link removed" });
  const name = (id: string) => cameras.find((c) => c.id === id)?.name ?? "Removed camera";
  return (
    <Panel title="Linked cameras" actions={editable && cameras.length > 1 && <Button onClick={() => setOpen({})}>Link cameras</Button>}>
      <QueryView query={links} rows={2}>
        {(items) =>
          items.length ? (
            <ul className="divide-y divide-line">
              {items.map((link) => {
                const label = `${name(link.from_camera_id)} ${link.both_ways ? "↔" : "→"} ${name(link.to_camera_id)}`;
                return (
                  <li key={link.id} className="space-y-2 px-4 py-3">
                    <p className="font-medium">{label}</p>
                    <p className="text-[13px] text-muted">{link.min_seconds} to {link.max_seconds} s</p>
                    {editable && (
                      <div className="flex gap-2">
                        <Button aria-label={`Edit ${label}`} onClick={() => setOpen({ edit: link })}>Edit</Button>
                        <Button aria-label={`Remove ${label}`} disabled={remove.isPending} onClick={() => remove.mutate(link)} className="text-critical">Remove</Button>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          ) : (
            <Empty title="No cameras are linked">{cameras.length > 1 ? "Clothing colours are compared only between linked cameras." : "You need at least two cameras."}</Empty>
          )
        }
      </QueryView>
      {open && <LinkDialog link={open.edit} cameras={cameras} onClose={() => setOpen(null)} />}
    </Panel>
  );
}

function Way({ movement, onClose }: { movement: Movement; onClose: () => void }) {
  const { workspace } = useMe();
  const way = useQuery({ queryKey: ["movements", "way", movement.id], queryFn: () => api<Movement[]>(`/associations/${movement.id}/sequence`) });
  return (
    <Dialog open onClose={onClose} title="Possible way" description="The best match before and after this one. Each step can be wrong, so a longer way is less certain.">
      <QueryView query={way}>
        {(steps) => (
          <ol className="space-y-3">
            {steps.map((step, i) => (
              <li key={step.id} className="flex items-center gap-3">
                {i === 0 && <span>{step.from_camera}, person {step.from_number}, until {formatDateTime(step.left_at, workspace.timezone)}</span>}
                {i === 0 && <ArrowRight aria-hidden className="size-4 shrink-0 text-muted" />}
                <span>{step.to_camera}, person {step.to_number}, from {formatDateTime(step.appeared_at, workspace.timezone)}</span>
              </li>
            ))}
          </ol>
        )}
      </QueryView>
    </Dialog>
  );
}

function Suggestion({ movement }: { movement: Movement }) {
  const { can, workspace } = useMe();
  const [open, setOpen] = useState(false);
  const sides = [
    { side: "from", camera: movement.from_camera, number: movement.from_number, text: `Last seen ${formatDateTime(movement.left_at, workspace.timezone)}` },
    { side: "to", camera: movement.to_camera, number: movement.to_number, text: `First seen ${formatDateTime(movement.appeared_at, workspace.timezone)}` },
  ];
  const percent = (value: number) => `${Math.round(value * 100)}%`;
  return (
    <li className="grid gap-4 p-4 md:grid-cols-[auto_1fr]">
      <div className="flex items-center gap-3">
        {sides.map(({ side, camera, number }, i) => (
          <div key={side} className="flex items-center gap-3">
            {i > 0 && <ArrowRight aria-hidden className="size-4 text-muted" />}
            <ProtectedImage path={`/associations/${movement.id}/pictures/${side}`} alt={`Person ${number} at ${camera}`} className="h-36 w-20 rounded-md bg-black" />
          </div>
        ))}
      </div>
      <div className="min-w-0 space-y-2">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <p className="font-medium">{movement.from_camera} → {movement.to_camera}</p>
          <ReviewStatus value={movement.status} by={movement.reviewed_by} />
        </div>
        {sides.map(({ side, number, text }) => <p key={side} className="text-[13px] text-muted">Person {number}. {text}</p>)}
        <p className="text-[13px] text-muted">
          Clothing colours {percent(movement.colour_score)} alike, {formatSeconds(movement.left_at, movement.appeared_at)} apart, which fits the walking time {percent(movement.time_score)}
        </p>
        <div className="flex flex-wrap gap-2">
          {can("incidents.manage") && (
            <ReviewButtons
              value={movement.status}
              what={`person ${movement.from_number} to ${movement.to_number}`}
              refresh="movements"
              save={(status) => api(`/associations/${movement.id}/review`, { method: "PUT", body: { status } })}
            />
          )}
          <Button onClick={() => setOpen(true)}>Show possible way</Button>
        </div>
      </div>
      {open && <Way movement={movement} onClose={() => setOpen(false)} />}
    </li>
  );
}

export default function MovementsPage() {
  const cameras = useAllCameras();
  const [filters, setFilters] = useState({ status: "", camera_id: "", page: 1 });
  const change = (patch: Partial<typeof filters>) => setFilters((f) => ({ ...f, page: 1, ...patch }));
  const query = useQuery({
    queryKey: ["movements", "list", filters],
    queryFn: () => api<Page<Movement>>("/associations", { query: { ...filters, page_size: 10 } }),
    placeholderData: keepPreviousData,
  });
  return (
    <>
      <title>Movements · IntelliGuard X</title>
      <PageHeader title="Movements" description="People who may have walked from one camera to another, by clothing colours and walking time. Many people dress alike, so check each suggestion before you rely on it." />
      <QueryView query={cameras}>
        {({ items }) => (
          <div className="grid items-start gap-4 xl:grid-cols-[1fr_22rem]">
            <Panel>
              <div className="flex flex-wrap gap-2 border-b border-line p-3">
                <Filter label="Filter by review" value={filters.status} options={REVIEW_OPTIONS} onChange={(status) => change({ status })} />
                <Filter label="Filter by camera" value={filters.camera_id} options={[["", "All cameras"], ...items.map((c) => [c.id, c.name] as const)]} onChange={(camera_id) => change({ camera_id })} />
              </div>
              <QueryView query={query}>
                {(page) =>
                  page.items.length ? (
                    <>
                      <ul className="divide-y divide-line">{page.items.map((m) => <Suggestion key={m.id} movement={m} />)}</ul>
                      <Pagination page={page.page} pageSize={page.page_size} total={page.total} onChange={(p) => change({ page: p })} />
                    </>
                  ) : (
                    <Empty title={filters.status || filters.camera_id ? "No matching movements" : "No movements yet"}>Suggestions appear when someone leaves one linked camera and someone similar appears at another.</Empty>
                  )
                }
              </QueryView>
            </Panel>
            <Links cameras={items} />
          </div>
        )}
      </QueryView>
    </>
  );
}
