"use client";
import { useState } from "react";
import { FeedbackButtons } from "@/components/feedback";
import { EvidenceMedia, PathView, Snapshot } from "@/components/security";
import { Button } from "@/components/ui/button";
import { Empty, Facts, Panel } from "@/components/ui/display";
import { useAction } from "@/hooks/use-action";
import { useMe } from "@/hooks/use-me";
import { fetchFile } from "@/lib/api";
import { formatBytes, formatDateTime, formatSeconds } from "@/lib/format";
import { describeEnd, describeEvidence, EVENT_TYPES, GROUPING, MOMENTS } from "@/lib/security";
import type { Evidence, SecurityEvent } from "@/types/api";

function DownloadButton({ item }: { item: Evidence }) {
  const { can } = useMe();
  const download = useAction({
    run: () => fetchFile(`/evidence/${item.id}/download`),
    refresh: ["audit"],
    onSuccess: ({ blob, name }) => {
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
    },
  });
  if (!can("evidence.manage")) return null;
  return <Button disabled={download.isPending} onClick={() => download.mutate()}>Download {item.kind}, {formatBytes(item.size_bytes)}</Button>;
}

/** The evidence of one event, and why the software reported it. */
export function EventView({ event }: { event: SecurityEvent }) {
  const { can, workspace } = useMe();
  const [kind, setKind] = useState<Evidence["kind"]>("snapshot");
  const [marks, setMarks] = useState(true);
  const item = event.evidence.find((e) => e.kind === kind) ?? event.evidence[0];
  const notice = describeEvidence(event);
  const time = (iso: string) => formatDateTime(iso, workspace.timezone);
  const pressed = "text-muted aria-pressed:border-ink aria-pressed:text-ink";
  return (
    <div className="space-y-4">
      <Panel title="Evidence">
        {!can("evidence.view") ? (
          <Empty title="Your role cannot view evidence" />
        ) : (
          <>
            {item ? (
              <>
                <div className="relative bg-black" style={{ aspectRatio: `${item.width} / ${item.height}` }}>
                  {item.kind === "snapshot" ? <Snapshot key={item.id} event={event} item={item} marks={marks} /> : <EvidenceMedia key={item.id} item={item} alt={`Clip: ${event.summary}`} />}
                </div>
                <div className="flex flex-wrap items-center gap-2 border-t border-line p-3">
                  <div role="group" aria-label="Show" className="flex gap-2">
                    {event.evidence.map((e) => (
                      <Button key={e.id} aria-pressed={e.id === item.id} onClick={() => setKind(e.kind)} className={pressed}>
                        {e.kind === "snapshot" ? "Snapshot" : `Clip, ${formatSeconds(e.starts_at, e.ends_at)}`}
                      </Button>
                    ))}
                  </div>
                  {item.kind === "snapshot" && <Button aria-pressed={marks} onClick={() => setMarks(!marks)} className={pressed}>Markings</Button>}
                  <span className="ml-auto"><DownloadButton item={item} /></span>
                </div>
              </>
            ) : event.details.path && event.type === "anomaly" ? (
              <PathView path={event.details.path} />
            ) : (
              <Empty title={event.evidence_status === "pending" ? "Recording…" : "No evidence"}>{notice}</Empty>
            )}
            {item && notice && <p role="status" className="border-t border-line px-4 py-2.5 text-[13px] text-muted">{notice}</p>}
          </>
        )}
      </Panel>
      <Panel title="Why this was reported">
        <div className="space-y-4 p-4">
          <p>{event.summary}</p>
          <Facts
            items={[
              ["Type", EVENT_TYPES[event.type]],
              [event.type === "boundary_crossing" ? "Boundary" : event.type === "zone_entry" || event.type === "loitering" ? "Zone" : "Rule", event.rule_name],
              ["Schedule", event.details.schedule ?? "Always active"],
              ...(event.track_number === null
                ? []
                : ([
                    ["Object", `${event.class_name}, number ${event.track_number}`],
                    ["Detection confidence", `${Math.round((event.confidence ?? 0) * 100)}%`],
                    ["Model", event.model],
                  ] as [string, string][])),
              ["Time", time(event.occurred_at)],
              ["Reported after", `${Math.max(0, event.details.detected_at - Date.parse(event.occurred_at) / 1000).toFixed(1)} s`],
              ...(MOMENTS.includes(event.type)
                ? []
                : ([["Ended", event.ended_at ? `${describeEnd(event.end_reason)}, after ${formatSeconds(event.occurred_at, event.ended_at)}` : "Still going on"]] as [string, string][])),
              ...(event.grouped_by ? ([["Grouping", GROUPING[event.grouped_by]!]] as [string, string][]) : []),
            ]}
          />
          {event.details.reasons && event.details.reasons.length > 0 && (
            <div className="border-t border-line pt-3">
              <h3 className="mb-1 text-[13px] font-medium">What differed most</h3>
              <ul className="space-y-1 text-[13px]">
                {event.details.reasons.map((r) => <li key={r.feature}>{r.label}: {r.value}{r.low !== null && <span className="text-muted">, usually {r.low} to {r.high}</span>}</li>)}
              </ul>
            </div>
          )}
          <div className="border-t border-line pt-3">
            <h3 className="mb-2 text-[13px] font-medium">Was this right?</h3>
            <FeedbackButtons event={event} />
          </div>
          <div className="border-t border-line pt-3">
            <h3 className="mb-1 text-[13px] font-medium">Keep in mind</h3>
            <ul className="list-disc space-y-1 pl-4 text-[13px] text-muted">
              {event.details.limitations.map((text) => <li key={text}>{text}</li>)}
            </ul>
          </div>
        </div>
      </Panel>
    </div>
  );
}
