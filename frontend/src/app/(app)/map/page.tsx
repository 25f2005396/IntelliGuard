"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRef, useState } from "react";
import { CameraState } from "@/components/camera-view";
import { SeverityLabel, StatusLabel } from "@/components/security";
import { SiteMap, type Chosen, type Layout } from "@/components/site-map";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Empty, PageHeader, Panel, QueryView } from "@/components/ui/display";
import { Field, Filter, FormError, Input, Select } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useAllCameras } from "@/hooks/use-cameras";
import { useMe } from "@/hooks/use-me";
import { useRules } from "@/hooks/use-rules";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { AREA_KINDS } from "@/lib/plan";
import { RECTANGLE, shapeProblem } from "@/lib/shapes";
import type { AreaKind, Camera, CameraLink, FloorPlan, MapState, Placement } from "@/types/api";

const layoutOf = (plan: FloorPlan): Layout => ({ placements: plan.placements, areas: plan.areas.map(({ name, kind, polygon, zone_id }) => ({ name, kind, polygon, zone_id })) });

function PlanDialog({ plan, onClose, onSaved }: { plan?: FloorPlan; onClose: () => void; onSaved: (plan: FloorPlan) => void }) {
  const [name, setName] = useState(plan?.name ?? "");
  const [level, setLevel] = useState(String(plan?.level ?? 0));
  const [picture, setPicture] = useState<File | null>(null);
  const created = useRef(plan?.id);
  const save = useAction<void, FloorPlan>({
    run: async () => {
      const body = { name, level: Number(level) };
      let saved = await api<FloorPlan>(created.current ? `/floor-plans/${created.current}` : "/floor-plans", { method: created.current ? "PUT" : "POST", body });
      created.current = saved.id; // A second try after a wrong picture must not add the plan again.
      if (picture) saved = await api<FloorPlan>(`/floor-plans/${saved.id}/picture`, { method: "PUT", body: picture });
      return saved;
    },
    refresh: ["floors", "audit"],
    success: "Floor plan saved",
    onSuccess: onSaved,
    quiet: true,
  });
  const valid = !!name.trim() && Number.isInteger(Number(level)) && level !== "";
  return (
    <Dialog open onClose={onClose} title={plan ? `Edit ${plan.name}` : "Add floor plan"}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); if (valid) save.mutate(); }}>
        <FormError>{save.error?.message}</FormError>
        <Field label="Name">{(p) => <Input {...p} value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />}</Field>
        <Field label="Floor" hint="0 is the ground floor. Floors below it are negative.">{(p) => <Input {...p} type="number" min={-20} max={200} step={1} value={level} onChange={(e) => setLevel(e.target.value)} />}</Field>
        <Field label="Picture" hint={`PNG or JPEG, at most 8 MB. ${plan?.has_picture ? "Without a new one, the picture stays." : "Optional. Without one you get an empty sheet."}`}>
          {(p) => <input {...p} type="file" accept="image/png,image/jpeg" onChange={(e) => setPicture(e.target.files?.[0] ?? null)} className="block w-full text-[13px] file:mr-3 file:h-8 file:rounded-md file:border file:border-line-strong/60 file:bg-raised file:px-3 file:text-ink" />}
        </Field>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={!valid || save.isPending}>{save.isPending ? "Saving…" : "Save floor plan"}</Button>
        </div>
      </form>
    </Dialog>
  );
}

const SLIDERS = [
  { key: "direction", label: "Direction", min: 0, max: 359, step: 1, scale: 1, unit: "°" },
  { key: "angle", label: "Width of view", min: 10, max: 360, step: 1, scale: 1, unit: "°" },
  { key: "reach", label: "Reach", min: 1, max: 100, step: 1, scale: 100, unit: "% of the plan width" },
] as const;

function EditPanel({ plan, plans, cameras, layout, chosen, onChange, onChoose, onClose }: {
  plan: FloorPlan;
  plans: FloorPlan[];
  cameras: Camera[];
  layout: Layout;
  chosen: Chosen;
  onChange: (layout: Layout) => void;
  onChoose: (chosen: Chosen) => void;
  onClose: () => void;
}) {
  const rules = useRules();
  const save = useAction({
    run: () => api(`/floor-plans/${plan.id}/layout`, { method: "PUT", body: layout }),
    refresh: ["floors", "audit"],
    success: "Layout saved",
    onSuccess: onClose,
  });
  const taken = new Set([...layout.placements, ...plans.filter((p) => p.id !== plan.id).flatMap((p) => p.placements)].map((p) => p.camera_id));
  const free = cameras.filter((c) => !taken.has(c.id));
  const place = chosen && "camera" in chosen ? layout.placements.find((p) => p.camera_id === chosen.camera) : undefined;
  const index = chosen && "area" in chosen ? chosen.area : -1;
  const area = layout.areas[index];
  const setPlace = (change: Partial<Placement>) => onChange({ ...layout, placements: layout.placements.map((p) => (p === place ? { ...p, ...change } : p)) });
  const setArea = (change: Partial<Layout["areas"][number]>) => onChange({ ...layout, areas: layout.areas.map((a, i) => (i === index ? { ...a, ...change } : a)) });
  const nameOf = (id: string) => cameras.find((c) => c.id === id)?.name ?? "";
  const problem = layout.areas.map((a) => (a.name.trim() ? shapeProblem("zone", a.polygon) : "Every area needs a name.")).find(Boolean);
  return (
    <Panel title="Edit layout">
      <div className="space-y-4 p-4">
        <Select
          aria-label="Place a camera"
          value=""
          disabled={!free.length}
          onChange={(e) => {
            onChange({ ...layout, placements: [...layout.placements, { camera_id: e.target.value, x: 0.5, y: 0.5, direction: 0, angle: 90, reach: 0.2 }] });
            onChoose({ camera: e.target.value });
          }}
        >
          <option value="">{free.length ? "Place a camera…" : "All cameras are placed"}</option>
          {free.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Select>
        <Button
          onClick={() => {
            onChange({ ...layout, areas: [...layout.areas, { name: `Area ${layout.areas.length + 1}`, kind: "monitored", polygon: RECTANGLE, zone_id: null }] });
            onChoose({ area: layout.areas.length });
          }}
        >
          Add area
        </Button>
        {place && (
          <fieldset className="space-y-3 border-t border-line pt-4">
            <legend className="sr-only">{nameOf(place.camera_id)}</legend>
            <p className="font-medium">{nameOf(place.camera_id)}</p>
            {SLIDERS.map(({ key, label, scale, unit, ...range }) => (
              <Field key={key} label={`${label}, ${Math.round(place[key] * scale)}${unit}`}>
                {(p) => <input {...p} {...range} type="range" value={place[key] * scale} onChange={(e) => setPlace({ [key]: Number(e.target.value) / scale })} className="w-full accent-info" />}
              </Field>
            ))}
            <p className="text-[13px] text-muted">Drag the camera, or move it with the arrow keys. The view is an estimate and promises nothing.</p>
            <Button className="text-critical" onClick={() => { onChange({ ...layout, placements: layout.placements.filter((p) => p !== place) }); onChoose(null); }}>Take off the plan</Button>
          </fieldset>
        )}
        {area && (
          <fieldset className="space-y-3 border-t border-line pt-4">
            <legend className="sr-only">Area</legend>
            <Field label="Area name">{(p) => <Input {...p} value={area.name} maxLength={80} onChange={(e) => setArea({ name: e.target.value })} />}</Field>
            <Field label="Kind">
              {(p) => <Select {...p} value={area.kind} onChange={(e) => setArea({ kind: e.target.value as AreaKind })}>{Object.entries(AREA_KINDS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select>}
            </Field>
            <Field label="Shown by zone" hint="Incidents of this zone then appear here instead of at the camera.">
              {(p) => (
                <Select {...p} value={area.zone_id ?? ""} onChange={(e) => setArea({ zone_id: e.target.value || null })}>
                  <option value="">None</option>
                  {rules.data?.zones.map((z) => <option key={z.id} value={z.id}>{z.name}, {nameOf(z.camera_id)}</option>)}
                </Select>
              )}
            </Field>
            <p className="text-[13px] text-muted">Drag the corners. Click the plan to add one, and press Delete on a corner to remove it.</p>
            <Button className="text-critical" onClick={() => { onChange({ ...layout, areas: layout.areas.toSpliced(index, 1) }); onChoose(null); }}>Remove area</Button>
          </fieldset>
        )}
        {problem && <p role="status" className="text-[13px] text-medium">{problem}</p>}
        <div className="flex justify-end gap-2 border-t border-line pt-4">
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!!problem || save.isPending} onClick={() => save.mutate()}>Save layout</Button>
        </div>
      </div>
    </Panel>
  );
}

function CameraPanel({ camera, state, onClose }: { camera: Camera; state?: MapState; onClose: () => void }) {
  const { workspace } = useMe();
  const incidents = state?.incidents.filter((i) => i.camera_id === camera.id) ?? [];
  const events = state?.events.filter((e) => e.camera_id === camera.id).slice(0, 8) ?? [];
  return (
    <Panel title={camera.name} actions={<Button onClick={onClose}>Close</Button>}>
      <div className="space-y-1 border-b border-line px-4 py-3">
        <CameraState camera={camera} />
        {camera.location && <p className="text-muted">{camera.location}</p>}
        <Link href={`/cameras/${camera.id}`} className="block text-info hover:underline">Open live video and details</Link>
      </div>
      <h3 className="px-4 pt-3 text-[13px] font-medium text-muted">Open incidents</h3>
      {incidents.length ? (
        <ul className="divide-y divide-line">
          {incidents.map((i) => (
            <li key={i.incident_id} className="px-4 py-2">
              <Link href={`/incidents/${i.incident_id}`} className="hover:underline">{i.number}: {i.title}</Link>
              <span className="flex gap-4 text-[13px]"><SeverityLabel value={i.priority} /><StatusLabel value={i.status} /></span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="px-4 pb-3">None</p>
      )}
      <h3 className="border-t border-line px-4 pt-3 text-[13px] font-medium text-muted">Events of the last day</h3>
      {events.length ? (
        <ul className="pb-2">
          {events.map((e) => <li key={e.event_id} className="px-4 py-1.5">{e.summary}<span className="block font-mono text-[13px] text-muted">{formatDateTime(e.occurred_at, workspace.timezone)}</span></li>)}
        </ul>
      ) : (
        <p className="px-4 pb-3">None</p>
      )}
    </Panel>
  );
}

function PlanView({ plan, plans, cameras, onEditPlan }: { plan: FloorPlan; plans: FloorPlan[]; cameras: Camera[]; onEditPlan: () => void }) {
  const { can } = useMe();
  const [draft, setDraft] = useState<Layout | null>(null);
  const [chosen, setChosen] = useState<Chosen>(null);
  const [removing, setRemoving] = useState(false);
  const links = useQuery({ queryKey: ["movements", "links"], queryFn: () => api<CameraLink[]>("/camera-links") });
  const state = useQuery({ queryKey: ["incidents", "map", plan.id], queryFn: () => api<MapState>(`/floor-plans/${plan.id}/state`), enabled: can("incidents.view"), refetchInterval: 15_000 });
  const remove = useAction({ run: () => api(`/floor-plans/${plan.id}`, { method: "DELETE" }), refresh: ["floors", "audit"], success: "Floor plan removed" });
  const layout = draft ?? layoutOf(plan);
  const camera = chosen && "camera" in chosen ? cameras.find((c) => c.id === chosen.camera) : undefined;
  const stop = () => { setDraft(null); setChosen(null); };
  const count = state.data?.incidents.length ?? 0;
  return (
    <div className="grid items-start gap-4 xl:grid-cols-[1fr_22rem]">
      <div className="min-w-0 space-y-2">
        <SiteMap plan={plan} layout={layout} cameras={cameras} links={links.data ?? []} state={draft ? undefined : state.data} chosen={chosen} onChoose={setChosen} onChange={draft ? setDraft : undefined} />
        <p className="text-[13px] text-muted">The blue areas are estimates of what cameras see, not guaranteed views. Dotted lines join linked cameras. Incidents appear at their camera, or at the area of their zone.</p>
        {state.error && <p role="alert" className="text-[13px] text-critical">Incidents could not be loaded. {state.error.message}</p>}
      </div>
      {draft ? (
        <EditPanel plan={plan} plans={plans} cameras={cameras} layout={draft} chosen={chosen} onChange={setDraft} onChoose={setChosen} onClose={stop} />
      ) : camera ? (
        <CameraPanel camera={camera} state={state.data} onClose={() => setChosen(null)} />
      ) : (
        <Panel title={plan.name}>
          <div className="space-y-3 p-4">
            <p>{plan.placements.length} {plan.placements.length === 1 ? "camera" : "cameras"}, {plan.areas.length} {plan.areas.length === 1 ? "area" : "areas"}{state.data && `, ${count} open ${count === 1 ? "incident" : "incidents"}`}</p>
            <p className="text-muted">{plan.placements.length ? "Choose a camera on the plan to see its state, incidents and events." : "No cameras are placed on this plan yet."}</p>
            {can("cameras.manage") && (
              <div className="flex flex-wrap gap-2">
                <Button variant="primary" onClick={() => setDraft(layoutOf(plan))}>Edit layout</Button>
                <Button onClick={onEditPlan}>Edit floor plan</Button>
                <Button className="text-critical" onClick={() => setRemoving(true)}>Remove</Button>
              </div>
            )}
          </div>
        </Panel>
      )}
      <ConfirmDialog open={removing} title={`Remove ${plan.name}?`} description="Its picture, areas and camera positions are deleted. The cameras and their zones stay." confirm="Remove" busy={remove.isPending} onConfirm={() => remove.mutate()} onClose={() => setRemoving(false)} />
    </div>
  );
}

export default function MapPage() {
  const { can } = useMe();
  const plans = useQuery({ queryKey: ["floors"], queryFn: () => api<FloorPlan[]>("/floor-plans") });
  const cameras = useAllCameras();
  const [shown, setShown] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ plan?: FloorPlan } | null>(null);
  const add = can("cameras.manage") && <Button variant="primary" onClick={() => setEditing({})}>Add floor plan</Button>;
  return (
    <>
      <title>Digital Twin · IntelliGuard X</title>
      <PageHeader title="Digital Twin" description="Where cameras and areas are, and what is happening there now." actions={add} />
      <QueryView query={plans} rows={8}>
        {(items) => {
          const plan = items.find((p) => p.id === shown) ?? items[0];
          if (!plan) return <Panel><Empty title="No floor plans yet">{can("cameras.manage") ? "Add a plan of a floor, then place cameras and areas on it." : "Someone who manages cameras can add them."}</Empty></Panel>;
          return (
            <>
              {items.length > 1 && <Filter label="Floor" value={plan.id} options={items.map((p) => [p.id, `${p.level}: ${p.name}`])} onChange={setShown} className="mb-4 w-64 max-w-full" />}
              <QueryView query={cameras}>{(all) => <PlanView key={plan.id} plan={plan} plans={items} cameras={all.items} onEditPlan={() => setEditing({ plan })} />}</QueryView>
            </>
          );
        }}
      </QueryView>
      {editing && <PlanDialog plan={editing.plan} onClose={() => setEditing(null)} onSaved={(saved) => { setShown(saved.id); setEditing(null); }} />}
    </>
  );
}
