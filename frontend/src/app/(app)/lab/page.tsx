"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { ColumnChart } from "@/components/charts";
import { ExperimentDialog, useLabModels } from "@/components/research";
import { Button } from "@/components/ui/button";
import { Cell, Empty, PageHeader, Panel, QueryView, Status, Table } from "@/components/ui/display";
import { Filter } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useMe } from "@/hooks/use-me";
import { useExperiments } from "@/hooks/use-research";
import { api, fetchFile, saveFile } from "@/lib/api";
import { cn } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";
import { best, describeConfig, formatMeasure, KINDS, MAIN, MEASURES, sameData, SPLITS } from "@/lib/research";
import { EVENT_TYPES } from "@/lib/security";
import type { Experiment, FeedbackQuality } from "@/types/api";

const TASKS = { detection: "Detection", pose: "Poses", faces: "Faces" };

/** Finished experiments on one set of data, next to each other. */
function Comparison({ experiments }: { experiments: Experiment[] }) {
  const groups = new Map<string, Experiment[]>();
  for (const e of experiments) groups.set(sameData(e), [...(groups.get(sameData(e)) ?? []), e]);
  const [chosen, setChosen] = useState("");
  const [measure, setMeasure] = useState("");
  const [hidden, setHidden] = useState<string[]>([]);
  const key = groups.has(chosen) ? chosen : [...groups.keys()][0]!;
  const all = groups.get(key)!.toReversed();
  const shown = all.filter((e) => !hidden.includes(e.id));
  const { kind } = all[0]!;
  const main = MAIN[kind];
  const metric = main.includes(measure) ? measure : main[0]!;
  const save = useAction<"csv" | "json", { blob: Blob; name: string }>({ run: (format) => fetchFile(`/experiments/export?format=${format}${shown.map((e) => `&ids=${e.id}`).join("")}`), onSuccess: saveFile });
  const name = (e: Experiment) => `${e.dataset_name}, version ${e.dataset_version}, ${SPLITS[e.config.split].toLowerCase()}${e.config.limit ? `, at most ${e.config.limit}` : ""}`;
  return (
    <Panel
      title="Comparison"
      actions={<div className="flex gap-2"><Button disabled={!shown.length || save.isPending} onClick={() => save.mutate("csv")}>Export CSV</Button><Button disabled={!shown.length || save.isPending} onClick={() => save.mutate("json")}>Export JSON</Button></div>}
    >
      <div className="flex flex-wrap items-center gap-2 border-b border-line p-4">
        <Filter label="Data" value={key} options={[...groups].map(([k, [e]]) => [k, `${KINDS[e!.kind]}: ${name(e!)}`] as const)} onChange={setChosen} className="w-96 max-w-full" />
        <Filter label="Measure" value={metric} options={main.map((k) => [k, MEASURES[k]!.label] as const)} onChange={setMeasure} />
        <span className="text-[13px] text-muted">Only results on exactly the same data are compared.</span>
      </div>
      {shown.length > 0 && <ColumnChart title={`${MEASURES[metric]!.label} by experiment`} unit={`${MEASURES[metric]!.label}. ${MEASURES[metric]!.better === "low" ? "Lower is better." : "Higher is better."}`} labels={shown.map((e, i) => `${i + 1}. ${e.name}`)} head="Experiment" format={(v) => formatMeasure(metric, v)} series={[{ name: MEASURES[metric]!.label, values: shown.map((e) => e.metrics[metric] ?? null) }]} />}
      <div className="border-t border-line">
        <Table head={["Shown", "Experiment", ...main.map((k) => MEASURES[k]!.label)]}>
          {all.map((e) => (
            <tr key={e.id} className="tabular-nums">
              <Cell><input type="checkbox" aria-label={`Show ${e.name}, ${describeConfig(kind, e.config)}`} checked={!hidden.includes(e.id)} onChange={() => setHidden((h) => (h.includes(e.id) ? h.filter((i) => i !== e.id) : [...h, e.id]))} className="size-4 accent-info" /></Cell>
              <Cell><Link href={`/experiments/${e.id}`} className="font-medium text-info hover:underline">{e.name}</Link><span className="block text-[13px] text-muted">{describeConfig(kind, e.config)}</span></Cell>
              {main.map((k) => {
                const top = best(k, shown.map((s) => s.metrics[k])).some((i) => shown[i] === e);
                return <Cell key={k} className={cn("whitespace-nowrap", top && "font-semibold")}>{formatMeasure(k, e.metrics[k])}{top && <span className="ml-1.5 text-[13px] font-normal text-ok">Best</span>}</Cell>;
              })}
            </tr>
          ))}
        </Table>
      </div>
    </Panel>
  );
}

function Quality({ data }: { data: FeedbackQuality }) {
  const { can } = useMe();
  const save = useAction({ run: () => fetchFile("/research/feedback/export"), onSuccess: saveFile });
  const judged = data.types.some((t) => t.valid || t.false_positive || t.needs_review || t.missed);
  return (
    <Panel title="What operators say" actions={judged && can("research.manage") && <Button disabled={save.isPending} onClick={() => save.mutate()}>Export judged events</Button>}>
      {!judged ? <Empty title="Nothing has been judged yet">Operators judge events on the pages of incidents. The judgements show here how often reports are right.</Empty> : (
        <>
          <Table head={["Type of event", "Reported", "Right", "False", "To be checked", "Missed", "Precision of judged ones"]}>
            {data.types.map((t) => (
              <tr key={t.event_type} className="tabular-nums">
                <Cell className="font-medium">{EVENT_TYPES[t.event_type]}</Cell><Cell>{t.reported}</Cell><Cell>{t.valid}</Cell><Cell>{t.false_positive}</Cell><Cell>{t.needs_review}</Cell><Cell>{t.missed}</Cell>
                <Cell>{t.precision === null ? "Not judged" : `${formatMeasure("precision", t.precision)} of ${t.valid + t.false_positive}`}</Cell>
              </tr>
            ))}
          </Table>
          {data.calibration.length > 0 && (
            <div className="border-t border-line">
              <ColumnChart title="Judged events by lowest confidence" unit="Judged events that would remain with this lowest confidence" labels={data.calibration.map((c) => `${Math.round(c.confidence * 100)}%`)} head="Lowest confidence" series={[{ name: "Right", values: data.calibration.map((c) => c.valid_kept) }, { name: "False", values: data.calibration.map((c) => c.false_kept) }]} />
              <p className="max-w-[80ch] px-4 pb-4 text-[13px] text-muted">
                Cameras use {data.current_confidences.map((c) => `${Math.round(c * 100)}%`).join(", ") || "no limit yet"}. Judged events are not a random sample, so confirm a new limit with an experiment. Nothing here changes a camera or trains a model.
              </p>
            </div>
          )}
        </>
      )}
    </Panel>
  );
}

function Models() {
  const { workspace } = useMe();
  return (
    <QueryView query={useLabModels()}>
      {({ models, deployments }) => (
        <div className="grid items-start gap-4 xl:grid-cols-[3fr_2fr]">
          <Panel title="Models">
            <Table head={["Model", "Task", "State", "Experiments", "Licence", "Checksum"]}>
              {models.map((m) => (
                <tr key={m.name}>
                  <Cell className="font-medium">{m.name}</Cell><Cell>{TASKS[m.task]}</Cell>
                  <Cell><Status tone={m.in_use ? "ok" : "off"}>{m.in_use ? "In use" : m.installed ? "Installed" : "Not installed"}</Status></Cell>
                  <Cell className="tabular-nums">{m.experiments}</Cell><Cell className="whitespace-nowrap">{m.license}</Cell><Cell><code className="text-[13px]">{m.sha256.slice(0, 12)}</code></Cell>
                </tr>
              ))}
            </Table>
          </Panel>
          <Panel title="Changes of the models in use">
            {deployments.length ? (
              <Table head={["When", "Task", "Change", "By"]}>
                {deployments.map((d, i) => <tr key={i}><Cell className="whitespace-nowrap tabular-nums">{formatDateTime(d.at, workspace.timezone)}</Cell><Cell>{TASKS[d.task]}</Cell><Cell>{d.before} to {d.after}</Cell><Cell>{d.by}</Cell></tr>)}
              </Table>
            ) : <Empty title="Never changed">The models chosen at installation are still in use.</Empty>}
          </Panel>
        </div>
      )}
    </QueryView>
  );
}

export default function LabPage() {
  const { can } = useMe();
  const experiments = useExperiments({ status: "done", page: 1, page_size: 100 });
  const quality = useQuery({ queryKey: ["feedback-quality"], queryFn: () => api<FeedbackQuality>("/research/feedback") });
  const [adding, setAdding] = useState(false);
  const add = can("research.manage") && <Button variant="primary" onClick={() => setAdding(true)}>New experiment</Button>;
  return (
    <>
      <title>Model Evaluation Lab · IntelliGuard X</title>
      <PageHeader title="Model Evaluation Lab" description="Compare models and settings on labelled data before you use them." actions={add} />
      <div className="space-y-4">
        <QueryView query={experiments}>
          {({ items, total }) => items.length
            ? <><Comparison experiments={items} />{total > items.length && <p className="text-[13px] text-muted">The newest {items.length} of {total} finished experiments are shown.</p>}</>
            : <Panel><Empty title="No finished experiments yet" action={<Link href="/experiments" className="text-info hover:underline">Open experiment tracking</Link>}>Results appear here side by side once experiments on the same data have finished.</Empty></Panel>}
        </QueryView>
        <QueryView query={quality}>{(data) => <Quality data={data} />}</QueryView>
        <Models />
      </div>
      {adding && <ExperimentDialog onClose={() => setAdding(false)} />}
    </>
  );
}
