import Link from "next/link";
import { SeverityLabel, StatusLabel } from "@/components/security";
import { Cell, Table } from "@/components/ui/display";
import { useMe } from "@/hooks/use-me";
import { formatDateTime } from "@/lib/format";
import type { Incident } from "@/types/api";

export function IncidentTable({ incidents, compact }: { incidents: Incident[]; compact?: boolean }) {
  const { workspace } = useMe();
  return (
    <Table head={["Priority", "Incident", "Status", ...(compact ? [] : ["Events", "Assigned to"]), "Last event"]}>
      {incidents.map((incident) => (
        <tr key={incident.id}>
          <Cell><SeverityLabel value={incident.priority} /></Cell>
          <Cell className="min-w-56">
            <Link href={`/incidents/${incident.id}`} className="font-medium hover:underline">{incident.title}</Link>
            <span className="block text-[13px] text-muted">
              Incident {incident.number}, {incident.camera_name}{incident.confirmed_at && ", confirmed"}
            </span>
          </Cell>
          <Cell><StatusLabel value={incident.status} /></Cell>
          {!compact && (
            <>
              <Cell className="tabular-nums">{incident.event_count}</Cell>
              <Cell className="text-muted">{incident.assignee?.full_name ?? "Nobody"}</Cell>
            </>
          )}
          <Cell className="whitespace-nowrap font-mono text-[13px] text-muted">{formatDateTime(incident.last_event_at, workspace.timezone)}</Cell>
        </tr>
      ))}
    </Table>
  );
}
