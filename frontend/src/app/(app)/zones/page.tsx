"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { PowerButton } from "@/components/camera-actions";
import { RuleForm } from "@/components/rule-form";
import { SeverityLabel } from "@/components/security";
import { ShapeCanvas, type Draft } from "@/components/shape-canvas";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Empty, PageHeader, Panel, QueryView } from "@/components/ui/display";
import { Filter } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useAllCameras } from "@/hooks/use-cameras";
import { useMe } from "@/hooks/use-me";
import { useRules, useSchedules } from "@/hooks/use-rules";
import { api } from "@/lib/api";
import type { Boundary, Camera, Zone } from "@/types/api";

type Rule = Zone | Boundary;
const isZone = (rule: Rule): rule is Zone => "polygon" in rule;

function describeRule(rule: Rule): string {
  if (!isZone(rule)) return rule.direction === "both" ? "Boundary, both directions" : "Boundary, one direction";
  const stays = rule.dwell_seconds ? `stays over ${rule.dwell_seconds} s` : "";
  return rule.kind === "restricted" ? ["Restricted zone", stays].filter(Boolean).join(", ") : `Monitored zone, ${stays}`;
}

function Editor({ camera, zones, boundaries }: { camera: Camera; zones: Zone[]; boundaries: Boundary[] }) {
  const { can } = useMe();
  const editable = can("zones.manage");
  const schedules = useSchedules();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [edited, setEdited] = useState<Rule | undefined>();
  const [removing, setRemoving] = useState<Rule | null>(null);
  const rules: Rule[] = [...zones, ...boundaries];
  const remove = useAction<Rule>({
    run: (rule) => api(`/${isZone(rule) ? "zones" : "boundaries"}/${rule.id}`, { method: "DELETE" }),
    refresh: ["rules", "audit"],
    success: `${removing?.name} removed`,
    onSuccess: () => setRemoving(null),
  });
  const scheduleOf = (rule: Rule) => {
    const id = rule.schedule_mode === "own" ? rule.schedule_id : rule.schedule_mode === "camera" ? camera.schedule_id : null;
    return id ? (schedules.data?.find((s) => s.id === id)?.name ?? "On schedule") : "Always";
  };
  const start = (next: Draft, rule?: Rule) => {
    setDraft(next);
    setEdited(rule);
  };

  return (
    <div className="grid items-start gap-4 xl:grid-cols-[1fr_22rem]">
      <div className="min-w-0">
        {!camera.detection.enabled && (
          <p role="alert" className="mb-4 rounded-md border border-high/50 bg-high/10 px-3 py-2 text-[13px]">
            <strong className="font-semibold">Detection is off for this camera,</strong> so its zones and boundaries report nothing. Switch it on by editing the camera.
          </p>
        )}
        <ShapeCanvas
          camera={camera}
          zones={zones}
          boundaries={boundaries}
          draft={draft}
          onChange={(points) => setDraft((d) => d && { ...d, points })}
        />
      </div>
      {draft ? (
        <Panel title={`${edited ? "Edit" : "Add"} ${draft.kind}`}>
          <RuleForm camera={camera} rule={edited} draft={draft} onDraft={(change) => setDraft((d) => d && { ...d, ...change })} onClose={() => setDraft(null)} />
        </Panel>
      ) : (
        <Panel title="Zones and boundaries" actions={<PowerButton camera={camera} />}>
          {editable && (
            <div className="flex gap-2 border-b border-line p-3">
              <Button variant="primary" onClick={() => start({ kind: "zone", points: [], direction: "both" })}>Add zone</Button>
              <Button onClick={() => start({ kind: "boundary", points: [], direction: "both" })}>Add boundary</Button>
            </div>
          )}
          {rules.length ? (
            <ul className="divide-y divide-line">
              {rules.map((rule) => (
                <li key={rule.id} className="space-y-2 px-4 py-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="break-words font-medium">{rule.name}</p>
                      <p className="text-[13px] text-muted">{describeRule(rule)}</p>
                      <p className="text-[13px] text-muted">{rule.classes.join(", ")}. {rule.is_enabled ? scheduleOf(rule) : "Switched off"}.</p>
                    </div>
                    <SeverityLabel value={rule.severity} />
                  </div>
                  {editable && (
                    <div className="flex gap-2">
                      <Button
                        aria-label={`Edit ${rule.name}`}
                        onClick={() => start(isZone(rule) ? { kind: "zone", points: rule.polygon, direction: "both" } : { kind: "boundary", points: rule.line, direction: rule.direction }, rule)}
                      >
                        Edit
                      </Button>
                      <Button aria-label={`Remove ${rule.name}`} onClick={() => setRemoving(rule)} className="text-critical">Remove</Button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <Empty title="Nothing is watched here yet">
              {editable ? "Add a zone to report people who enter it or stay too long, or a boundary to report crossings." : "Someone with permission to edit zones can add them."}
            </Empty>
          )}
        </Panel>
      )}
      <ConfirmDialog
        open={!!removing}
        title={`Remove ${removing?.name}?`}
        description="It stops reporting at once. Events that it has already reported are kept."
        confirm="Remove"
        busy={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing)}
        onClose={() => setRemoving(null)}
      />
    </div>
  );
}

function Zones() {
  const { can } = useMe();
  const cameras = useAllCameras();
  const rules = useRules();
  const asked = useSearchParams().get("camera");
  const [chosen, setChosen] = useState(asked);
  return (
    <QueryView query={cameras}>
      {({ items }) => {
        const camera = items.find((c) => c.id === chosen) ?? items.find((c) => c.is_enabled) ?? items[0];
        if (!camera)
          return (
            <Panel>
              <Empty title="No cameras yet" action={can("cameras.manage") && <Link href="/cameras" className="text-info hover:underline">Add a camera</Link>} />
            </Panel>
          );
        return (
          <>
            <Filter label="Camera" value={camera.id} options={items.map((c) => [c.id, c.name])} onChange={setChosen} className="mb-4 w-64 max-w-full" />
            <QueryView query={rules}>
              {(data) => (
                <Editor
                  key={camera.id}
                  camera={camera}
                  zones={data.zones.filter((z) => z.camera_id === camera.id)}
                  boundaries={data.boundaries.filter((b) => b.camera_id === camera.id)}
                />
              )}
            </QueryView>
          </>
        );
      }}
    </QueryView>
  );
}

export default function ZonesPage() {
  return (
    <>
      <title>Zones and Boundaries · IntelliGuard X</title>
      <PageHeader title="Zones and Boundaries" />
      <Suspense>
        <Zones />
      </Suspense>
    </>
  );
}
