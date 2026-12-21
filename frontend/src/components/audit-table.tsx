import { Cell, Empty, Status, Table } from "@/components/ui/display";
import { useMe } from "@/hooks/use-me";
import { describeAction, describeDetails, formatDateTime } from "@/lib/format";
import type { AuditEntry } from "@/types/api";

export function AuditTable({ entries, compact }: { entries: AuditEntry[]; compact?: boolean }) {
  const { workspace } = useMe();
  if (!entries.length) return <Empty title="No matching entries" />;
  const head = ["Time", "Action", "By", "Target"];
  return (
    <Table head={compact ? head : [...head, "Details", "Address"]}>
      {entries.map((entry) => (
        <tr key={entry.id}>
          <Cell className="whitespace-nowrap font-mono text-[13px] text-muted">
            {formatDateTime(entry.created_at, workspace.timezone)}
          </Cell>
          <Cell>
            <Status tone={entry.outcome === "success" ? "off" : "medium"}>
              {describeAction(entry.action, entry.outcome)}
            </Status>
          </Cell>
          <Cell>{entry.actor_label ?? <span className="text-muted">Unknown</span>}</Cell>
          <Cell className="text-muted">{entry.target_label}</Cell>
          {!compact && (
            <>
              <Cell className="min-w-48 text-muted">{describeDetails(entry.details)}</Cell>
              <Cell className="font-mono text-[13px] text-muted">{entry.ip_address}</Cell>
            </>
          )}
        </tr>
      ))}
    </Table>
  );
}
