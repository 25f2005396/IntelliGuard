"use client";
import Link from "next/link";
import { useState } from "react";
import { EventView } from "@/components/event-view";
import { SeverityLabel } from "@/components/security";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Cell, Table } from "@/components/ui/display";
import { useMe } from "@/hooks/use-me";
import { formatDateTime } from "@/lib/format";
import { EVENT_TYPES } from "@/lib/security";
import type { SecurityEvent } from "@/types/api";

export function EventTable({ events }: { events: SecurityEvent[] }) {
  const { workspace } = useMe();
  const [open, setOpen] = useState<string | null>(null);
  const shown = events.find((e) => e.id === open);
  return (
    <>
      <Table head={["Time", "Type", "What happened", "Camera", "Severity", ""]}>
        {events.map((event) => (
          <tr key={event.id}>
            <Cell className="whitespace-nowrap font-mono text-[13px] text-muted">{formatDateTime(event.occurred_at, workspace.timezone)}</Cell>
            <Cell className="whitespace-nowrap">{EVENT_TYPES[event.type]}</Cell>
            <Cell className="min-w-64">{event.summary}</Cell>
            <Cell>{event.camera_name}</Cell>
            <Cell><SeverityLabel value={event.severity} /></Cell>
            <Cell className="text-right">
              {event.incident_id ? (
                <Link href={`/incidents/${event.incident_id}`} className="whitespace-nowrap text-info hover:underline">Open incident</Link>
              ) : (
                <Button onClick={() => setOpen(event.id)}>Details</Button>
              )}
            </Cell>
          </tr>
        ))}
      </Table>
      {shown && (
        <Dialog open onClose={() => setOpen(null)} title={EVENT_TYPES[shown.type]}>
          <EventView event={shown} />
        </Dialog>
      )}
    </>
  );
}
