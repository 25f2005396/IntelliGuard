"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ExperimentDialog, ExperimentStatus } from "@/components/research";
import { Button } from "@/components/ui/button";
import { Cell, Empty, PageHeader, Pagination, Panel, QueryView, Table } from "@/components/ui/display";
import { Filter } from "@/components/ui/form";
import { useMe } from "@/hooks/use-me";
import { useDatasets, useExperiments } from "@/hooks/use-research";
import { formatDateTime } from "@/lib/format";
import { describeConfig, EXPERIMENT_STATES, formatMeasure, KIND_OPTIONS, KINDS, MAIN, MEASURES, SPLITS } from "@/lib/research";

export default function ExperimentsPage() {
  const { can, workspace } = useMe();
  const router = useRouter();
  const [filters, setFilters] = useState({ kind: "", dataset_id: "", status: "", page: 1 });
  const [adding, setAdding] = useState(false);
  const experiments = useExperiments({ kind: filters.kind || undefined, dataset_id: filters.dataset_id || undefined, status: filters.status || undefined, page: filters.page, page_size: 25 });
  const datasets = useDatasets().data ?? [];
  const filter = (key: "kind" | "dataset_id" | "status") => (value: string) => setFilters((f) => ({ ...f, [key]: value, page: 1 }));
  const add = can("research.manage") && <Button variant="primary" onClick={() => setAdding(true)}>New experiment</Button>;
  const filtered = !!(filters.kind || filters.dataset_id || filters.status);
  return (
    <>
      <title>Experiment Tracking · IntelliGuard X</title>
      <PageHeader title="Experiment Tracking" description="Every measurement with its settings, data and environment, so it can be repeated." actions={add} />
      <div className="mb-4 flex flex-wrap gap-2">
        <Filter label="Type" value={filters.kind} options={KIND_OPTIONS} onChange={filter("kind")} />
        <Filter label="Dataset" value={filters.dataset_id} options={[["", "All datasets"], ...datasets.map((d) => [d.id, `${d.name}, version ${d.version}`] as const)]} onChange={filter("dataset_id")} className="w-60" />
        <Filter label="State" value={filters.status} options={[["", "All states"], ...Object.entries(EXPERIMENT_STATES).map(([k, v]) => [k, v.label] as const)]} onChange={filter("status")} />
      </div>
      <Panel>
        <QueryView query={experiments}>
          {({ items, total, page, page_size }) => items.length ? (
            <>
              <Table head={["Name", "Type", "Settings", "Data", "Main result", "State", "Added"]}>
                {items.map((e) => (
                  <tr key={e.id}>
                    <Cell><Link href={`/experiments/${e.id}`} className="font-medium text-info hover:underline">{e.name}</Link>{e.repeat_of && <span className="block text-[13px] text-muted">Repeated</span>}</Cell>
                    <Cell>{KINDS[e.kind]}</Cell>
                    <Cell>{describeConfig(e.kind, e.config)}</Cell>
                    <Cell>{e.dataset_name}, version {e.dataset_version}<span className="block text-[13px] text-muted">{SPLITS[e.config.split]}{e.config.limit ? `, at most ${e.config.limit}` : ""}</span></Cell>
                    <Cell className="whitespace-nowrap tabular-nums">{e.status === "done" ? `${MEASURES[MAIN[e.kind][0]!]!.label} ${formatMeasure(MAIN[e.kind][0]!, e.metrics[MAIN[e.kind][0]!])}` : ""}</Cell>
                    <Cell><ExperimentStatus experiment={e} /></Cell>
                    <Cell className="whitespace-nowrap text-muted tabular-nums">{formatDateTime(e.created_at, workspace.timezone)}</Cell>
                  </tr>
                ))}
              </Table>
              <Pagination page={page} pageSize={page_size} total={total} onChange={(p) => setFilters((f) => ({ ...f, page: p }))} />
            </>
          ) : filtered ? <Empty title="No experiment matches these filters" /> : <Empty title="No experiments yet" action={add}>Measure a model on a registered dataset.</Empty>}
        </QueryView>
      </Panel>
      {adding && <ExperimentDialog onClose={() => setAdding(false)} onStarted={(e) => router.push(`/experiments/${e.id}`)} />}
    </>
  );
}
