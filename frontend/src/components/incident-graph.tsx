"use client";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Empty, Panel, QueryView } from "@/components/ui/display";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";
import { curve, LANE_LABEL, layout, ROW } from "@/lib/graph";
import { EVENT_TYPES, RELATIONS, SEVERITIES } from "@/lib/security";
import { useMe } from "@/hooks/use-me";
import type { Page, Relationship, SecurityEvent } from "@/types/api";

const LINE = { same_object: "stroke-line-strong", same_camera: "stroke-line-strong", repeat: "stroke-line-strong", combination: "stroke-info" } as const;
const DASH = { same_object: undefined, same_camera: "6 4", repeat: "2 4", combination: undefined } as const;
const FILL = { ok: "fill-ok", info: "fill-info", medium: "fill-medium", high: "fill-high", critical: "fill-critical", off: "fill-line-strong" } as const;

/** Events in order of time, one row for each object, and why the software related them. */
export function IncidentGraph({ incidentId, events, chosen, onChoose }: {
  incidentId: string;
  events: SecurityEvent[];
  chosen: string | null;
  onChoose: (id: string) => void;
}) {
  const { workspace } = useMe();
  const [active, setActive] = useState<string | null>(null);
  const relations = useQuery({
    queryKey: ["incidents", incidentId, "relations", events.length],
    queryFn: () => api<Page<Relationship>>("/intelligence/correlations", { query: { incident_id: incidentId, page_size: 100 } }),
  });
  return (
    <Panel title="How the events are related">
      <QueryView query={relations} rows={3}>
        {({ items, total }) => {
          if (!items.length) return <Empty title={events.length > 1 ? "No relations are recorded" : "Only one event so far"} />;
          const { nodes, edges, lanes, width, height } = layout(events, items);
          const about = edges.filter((e) => active ? e.relation.id === active : e.relation.source_event_id === chosen || e.relation.target_event_id === chosen);
          const used = Object.keys(RELATIONS).filter((kind) => items.some((r) => r.kind === kind)) as Relationship["kind"][];
          return (
            <>
              <div className="overflow-x-auto" tabIndex={0} role="group" aria-label="Graph of events">
                <svg width={width} height={height + 8} className="block">
                  {lanes.map((lane, i) => {
                    const [who, camera] = lane.split("\n");
                    return (
                      <g key={lane}>
                        <line x1={0} x2={width} y1={ROW * (i + 1)} y2={ROW * (i + 1)} className="stroke-line" />
                        <text x={16} y={ROW * (i + 0.5) - 3} className="fill-ink text-[13px]">{who}</text>
                        <text x={16} y={ROW * (i + 0.5) + 14} className="fill-muted text-[13px]">{camera!.length > 18 ? `${camera!.slice(0, 17)}…` : camera}</text>
                      </g>
                    );
                  })}
                  <line x1={LANE_LABEL} x2={LANE_LABEL} y1={0} y2={height} className="stroke-line" />
                  {edges.map((edge) => {
                    const { id, kind, reason } = edge.relation;
                    return (
                      <g key={id} onMouseEnter={() => setActive(id)} onMouseLeave={() => setActive(null)}>
                        <title>{reason}</title>
                        <path d={curve(edge)} fill="none" stroke="transparent" strokeWidth={14} />
                        <path d={curve(edge)} fill="none" className={LINE[kind]} strokeWidth={about.includes(edge) ? 3 : 1.5} strokeDasharray={DASH[kind]} />
                      </g>
                    );
                  })}
                  {nodes.map(({ event, x, y }) => (
                    <g
                      key={event.id}
                      role="button"
                      tabIndex={0}
                      aria-pressed={event.id === chosen}
                      aria-label={`${EVENT_TYPES[event.type]}, ${SEVERITIES[event.severity].label}, ${formatDateTime(event.occurred_at, workspace.timezone)}`}
                      onClick={() => onChoose(event.id)}
                      onKeyDown={(e) => {
                        if (e.key !== "Enter" && e.key !== " ") return;
                        e.preventDefault();
                        onChoose(event.id);
                      }}
                      className="cursor-pointer"
                    >
                      <rect x={x - 62} y={y - 20} width={124} height={58} fill="transparent" />
                      <circle cx={x} cy={y} r={event.id === chosen ? 10 : 7} className={cn(FILL[SEVERITIES[event.severity].tone], "stroke-panel")} strokeWidth={2} />
                      {event.id === chosen && <circle cx={x} cy={y} r={13} fill="none" className="stroke-ink" strokeWidth={1.5} />}
                      <text x={x} y={y + 28} textAnchor="middle" className="fill-muted text-[12px]">{EVENT_TYPES[event.type]}</text>
                    </g>
                  ))}
                </svg>
              </div>
              <div className="space-y-3 border-t border-line px-4 py-3 text-[13px]">
                <ul aria-label="Legend" className="flex flex-wrap gap-x-5 gap-y-1 text-muted">
                  {used.map((kind) => (
                    <li key={kind} className="flex items-center gap-2">
                      <svg aria-hidden width={24} height={4}><line x1={0} x2={24} y1={2} y2={2} className={LINE[kind]} strokeWidth={2} strokeDasharray={DASH[kind]} /></svg>
                      {RELATIONS[kind]}
                    </li>
                  ))}
                </ul>
                <ul aria-live="polite" className="space-y-1">
                  {about.map(({ relation }) => <li key={relation.id}>{RELATIONS[relation.kind]}: {relation.reason}.</li>)}
                  {!about.length && <li className="text-muted">Choose an event to read why it is part of this incident.</li>}
                </ul>
                {total > items.length && <p className="text-muted">Only the newest {items.length} of {total} relations are shown.</p>}
              </div>
            </>
          );
        }}
      </QueryView>
    </Panel>
  );
}
