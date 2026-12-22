"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { LineChart } from "@/components/charts";
import { ExperimentStatus } from "@/components/research";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Cell, Facts, Meter, PageHeader, Panel, QueryView, Table } from "@/components/ui/display";
import { FormError } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useMe } from "@/hooks/use-me";
import { api, fetchFile, saveFile } from "@/lib/api";
import { cn } from "@/lib/cn";
import { formatDateTime, formatSeconds } from "@/lib/format";
import { describeConfig, formatMeasure, KINDS, MAIN, MEASURES, SPLITS } from "@/lib/research";
import type { Experiment, ExperimentDetail } from "@/types/api";

const ENVIRONMENT: Record<string, string> = { device: "Ran on", processor: "Processor", system: "System", python: "Python", code: "Code", running_cameras: "Cameras switched on meanwhile" };
const ROW_NAMES = { detection: "Class", tracking: "Video", movement: "Kind of movement" };

function Actions({ experiment: e }: { experiment: ExperimentDetail }) {
  const router = useRouter();
  const { can } = useMe();
  const [removing, setRemoving] = useState(false);
  const active = e.status === "queued" || e.status === "running";
  const repeat = useAction({ run: () => api<Experiment>(`/experiments/${e.id}/repeat`, { method: "POST" }), refresh: ["experiments"], success: "Experiment added", onSuccess: ({ id }) => router.push(`/experiments/${id}`) });
  const cancel = useAction({ run: () => api(`/experiments/${e.id}/cancel`, { method: "POST" }), refresh: ["experiments", "experiment"], success: "Experiment cancelled" });
  const remove = useAction({ run: () => api(`/experiments/${e.id}`, { method: "DELETE" }), refresh: ["experiments"], success: "Experiment removed", onSuccess: () => router.push("/experiments") });
  const save = useAction({ run: () => fetchFile(`/experiments/export?format=json&ids=${e.id}`), onSuccess: saveFile });
  return (
    <div className="flex flex-wrap gap-2">
      {e.status === "done" && <Button disabled={save.isPending} onClick={() => save.mutate()}>Export</Button>}
      {can("research.manage") && (active
        ? <Button disabled={cancel.isPending} onClick={() => cancel.mutate()}>Cancel experiment</Button>
        : <><Button disabled={repeat.isPending} onClick={() => repeat.mutate()}>Repeat</Button><Button onClick={() => setRemoving(true)} className="text-critical">Remove</Button></>)}
      <ConfirmDialog open={removing} title={`Remove ${e.name}?`} description="Its results are deleted. This cannot be undone." confirm="Remove experiment" busy={remove.isPending} onConfirm={() => remove.mutate()} onClose={() => setRemoving(false)} />
    </div>
  );
}

function Results({ experiment: e }: { experiment: ExperimentDetail }) {
  const main = MAIN[e.kind];
  const others = Object.keys(MEASURES).filter((k) => !main.includes(k) && e.metrics[k] !== undefined);
  const columns = Object.keys(MEASURES).filter((k) => e.rows.some((r) => k in r));
  return (
    <>
      <dl className={cn("grid gap-px overflow-hidden rounded-md border border-line bg-line sm:grid-cols-2", main.length === 6 ? "xl:grid-cols-3" : "xl:grid-cols-4")}>
        {main.map((key) => (
          <div key={key} className="bg-panel px-4 py-3">
            <dt className="text-[13px] text-muted">{MEASURES[key]!.label}</dt>
            <dd className="mt-0.5 text-2xl font-semibold tabular-nums">{formatMeasure(key, e.metrics[key])}</dd>
            {MEASURES[key]!.about && <dd className="text-[13px] text-muted">{MEASURES[key]!.about}</dd>}
          </div>
        ))}
      </dl>
      <div className="grid items-start gap-4 xl:grid-cols-2">
        {e.curve.length > 1 && (
          <Panel title={e.kind === "movement" ? "ROC curve" : "Precision and recall by lowest confidence"}>
            {e.kind === "movement"
              ? <LineChart title="ROC curve" xLabel="False positive rate" x={e.curve.map((p) => p.false_positive_rate!)} series={[{ name: "Recall", values: e.curve.map((p) => p.recall!) }]} />
              : <LineChart title="Precision and recall" xLabel="Lowest confidence" x={e.curve.map((p) => p.at!)} series={[{ name: "Precision", values: e.curve.map((p) => p.precision!) }, { name: "Recall", values: e.curve.map((p) => p.recall!) }]} />}
          </Panel>
        )}
        <Panel title="More numbers"><div className="p-4"><Facts items={others.map((k) => [MEASURES[k]!.label, formatMeasure(k, e.metrics[k])])} /></div></Panel>
      </div>
      {e.rows.length > 0 && (
        <Panel title={`By ${ROW_NAMES[e.kind].toLowerCase()}`}>
          <Table head={[ROW_NAMES[e.kind], ...columns.map((k) => MEASURES[k]!.label), ...(e.kind === "movement" ? ["Reported"] : [])]}>
            {e.rows.map((r) => (
              <tr key={r.name} className="whitespace-nowrap tabular-nums">
                <Cell className="font-medium">{r.name.replaceAll("_", " ")}</Cell>
                {columns.map((k) => <Cell key={k}>{formatMeasure(k, r[k] as number | null)}</Cell>)}
                {e.kind === "movement" && <Cell>{formatMeasure("recall", r.reported as number)}</Cell>}
              </tr>
            ))}
          </Table>
        </Panel>
      )}
    </>
  );
}

export default function ExperimentPage() {
  const { id } = useParams<{ id: string }>();
  const { workspace } = useMe();
  const query = useQuery({
    queryKey: ["experiment", id],
    queryFn: () => api<ExperimentDetail>(`/experiments/${id}`),
    refetchInterval: ({ state }) => (state.data && ["queued", "running"].includes(state.data.status) ? 1000 : false),
  });
  return (
    <QueryView query={query} rows={8}>
      {(e) => (
        <>
          <title>{`${e.name} · IntelliGuard X`}</title>
          <PageHeader title={e.name} description={`${KINDS[e.kind]}: ${describeConfig(e.kind, e.config)}`} actions={<Actions experiment={e} />} />
          <div className="space-y-4">
            {e.status === "running" && <Panel><div className="p-4"><Meter label="Progress" value={(e.progress ?? 0) * 100} detail={`${Math.round((e.progress ?? 0) * 100)}%`} warnAt={101} /></div></Panel>}
            {e.error && <FormError>{e.error}</FormError>}
            {e.differs && (
              <p>
                This repeats <Link href={`/experiments/${e.repeat_of}`} className="text-info hover:underline">an earlier experiment</Link>.{" "}
                {e.differs.length ? `These results differ: ${e.differs.map((k) => MEASURES[k]?.label ?? k).join(", ")}.` : "All quality results are exactly the same."}
              </p>
            )}
            {e.status === "done" && <Results experiment={e} />}
            <div className="grid items-start gap-4 xl:grid-cols-2">
              <Panel title="Settings">
                <div className="p-4">
                  <Facts
                    items={[
                      ["State", <ExperimentStatus key="s" experiment={e} />],
                      ["Dataset", `${e.dataset_name}, version ${e.dataset_version}`],
                      ["Checksum of the data", <code key="c" className="text-[13px]">{e.dataset_checksum.slice(0, 16)}</code>],
                      ["Data", `${SPLITS[e.config.split]}${e.config.limit ? `, at most ${e.config.limit}` : ", all"}`],
                      ["Random seed", e.config.seed],
                      ["Added", `${formatDateTime(e.created_at, workspace.timezone)} by ${e.author_label}`],
                      ...(e.started_at && e.finished_at ? [["Took", formatSeconds(e.started_at, e.finished_at)] as [string, string]] : []),
                    ]}
                  />
                </div>
              </Panel>
              {Object.keys(e.environment).length > 0 && (
                <Panel title="Environment"><div className="p-4"><Facts items={Object.entries(e.environment).map(([k, v]) => [ENVIRONMENT[k] ?? k, String(v)])} /></div></Panel>
              )}
            </div>
          </div>
        </>
      )}
    </QueryView>
  );
}
