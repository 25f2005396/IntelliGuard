"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Status } from "@/components/ui/display";
import { Field, FormError, Input, Select } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useDatasets } from "@/hooks/use-research";
import { api } from "@/lib/api";
import { APPROACHES, EXPERIMENT_STATES, KINDS, SPLITS } from "@/lib/research";
import type { Experiment, LabModels } from "@/types/api";

export const useLabModels = () => useQuery({ queryKey: ["lab-models"], queryFn: () => api<LabModels>("/research/models") });

export function ExperimentStatus({ experiment: { status, progress } }: { experiment: Experiment }) {
  const { label, tone } = EXPERIMENT_STATES[status];
  return <Status tone={tone}>{label}{status === "running" && progress !== null && `, ${Math.round(progress * 100)}%`}</Status>;
}

export function ExperimentDialog({ onClose, onStarted }: { onClose: () => void; onStarted?: (experiment: Experiment) => void }) {
  const datasets = useDatasets();
  const ready = datasets.data?.filter((d) => d.status === "ready") ?? [];
  const models = useLabModels().data?.models.filter((m) => m.installed && m.task !== "faces") ?? [];
  const [name, setName] = useState("");
  const [datasetId, setDatasetId] = useState("");
  const [split, setSplit] = useState("test");
  const [model, setModel] = useState("");
  const [confidence, setConfidence] = useState("35");
  const [device, setDevice] = useState("auto");
  const [step, setStep] = useState("1");
  const [approach, setApproach] = useState("nearest");
  const [rate, setRate] = useState("1");
  const [limit, setLimit] = useState("0");
  const [seed, setSeed] = useState("1");
  const [problem, setProblem] = useState<string | null>(null);
  const dataset = ready.find((d) => d.id === datasetId);
  const start = useAction({
    run: () =>
      api<Experiment>("/experiments", {
        method: "POST",
        body: {
          name, dataset_id: datasetId, split, limit: Number(limit), seed: Number(seed),
          ...(dataset?.kind === "movement"
            ? { approach, allowed_rate: Number(rate) / 100 }
            : { model, confidence: Number(confidence) / 100, device, frame_step: Number(step) }),
        },
      }),
    refresh: ["experiments", "audit"],
    success: "Experiment added",
    onSuccess: (e) => { onClose(); onStarted?.(e); },
    quiet: true,
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const issue = !name.trim() ? "Enter a name." : !dataset ? "Choose a dataset." : dataset.kind !== "movement" && !model ? "Choose a model." : null;
    setProblem(issue);
    if (!issue) start.mutate();
  };
  return (
    <Dialog open onClose={onClose} title="New experiment" description="Experiments run one after the other and share the computer with the cameras. No camera setting is changed.">
      <form method="post" noValidate onSubmit={submit} className="space-y-4">
        <FormError>{problem ?? start.error?.message}</FormError>
        <Field label="Name">{(p) => <Input {...p} value={name} maxLength={120} autoComplete="off" onChange={(e) => setName(e.target.value)} />}</Field>
        <Field label="Dataset" hint={datasets.data && !ready.length ? "Register a dataset first." : undefined}>
          {(p) => (
            <Select {...p} value={datasetId} onChange={(e) => setDatasetId(e.target.value)}>
              <option value="">Choose a dataset</option>
              {ready.map((d) => <option key={d.id} value={d.id}>{d.name}, version {d.version} ({KINDS[d.kind!].toLowerCase()})</option>)}
            </Select>
          )}
        </Field>
        {dataset && (
          <>
            <Field label="Data" hint={split === "val" ? "Use this to choose settings." : "Use this for final results only, not to choose settings."}>
              {(p) => (
                <Select {...p} value={split} onChange={(e) => setSplit(e.target.value)}>
                  {(["test", "val"] as const).filter((s) => dataset.statistics.splits?.[s].items).map((s) => <option key={s} value={s}>{SPLITS[s]}, {dataset.statistics.splits![s].items} {dataset.statistics.unit}</option>)}
                </Select>
              )}
            </Field>
            {dataset.kind === "movement" ? (
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Approach">{(p) => <Select {...p} value={approach} onChange={(e) => setApproach(e.target.value)}>{Object.entries(APPROACHES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
                <Field label="Normal ones that may be reported, %">{(p) => <Input {...p} type="number" min={0.1} max={20} step={0.1} value={rate} onChange={(e) => setRate(e.target.value)} />}</Field>
              </div>
            ) : (
              <>
                <Field label="Model">
                  {(p) => (
                    <Select {...p} value={model} onChange={(e) => setModel(e.target.value)}>
                      <option value="">Choose a model</option>
                      {models.map((m) => <option key={m.name} value={m.name}>{m.name}{m.in_use ? " (in use)" : ""}</option>)}
                    </Select>
                  )}
                </Field>
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label="Lowest confidence, %">{(p) => <Input {...p} type="number" min={5} max={95} value={confidence} onChange={(e) => setConfidence(e.target.value)} />}</Field>
                  <Field label="Runs on">{(p) => <Select {...p} value={device} onChange={(e) => setDevice(e.target.value)}><option value="auto">GPU if there is one</option><option value="cuda">GPU</option><option value="cpu">Processor</option></Select>}</Field>
                </div>
                {dataset.kind === "tracking" && <Field label="Use every so many pictures" hint="3 means every third one, as with a slower camera.">{(p) => <Input {...p} type="number" min={1} max={30} value={step} onChange={(e) => setStep(e.target.value)} />}</Field>}
              </>
            )}
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={dataset.kind === "tracking" ? "Pictures of each video" : "Largest number"} hint="0 uses all.">{(p) => <Input {...p} type="number" min={0} value={limit} onChange={(e) => setLimit(e.target.value)} />}</Field>
              <Field label="Random seed" hint="The same seed chooses the same data.">{(p) => <Input {...p} type="number" min={0} value={seed} onChange={(e) => setSeed(e.target.value)} />}</Field>
            </div>
          </>
        )}
        <div className="flex items-center justify-end gap-2">
          {datasets.data && !ready.length && <Link href="/datasets" className="mr-auto text-info hover:underline">Datasets</Link>}
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={start.isPending}>Start experiment</Button>
        </div>
      </form>
    </Dialog>
  );
}
