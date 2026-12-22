"use client";
import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Cell, Empty, Facts, PageHeader, Panel, QueryView, Status, Table, type Tone } from "@/components/ui/display";
import { Field, FormError, Input, Select, Textarea } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useMe } from "@/hooks/use-me";
import { useDatasets } from "@/hooks/use-research";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { KINDS, SPLITS } from "@/lib/research";
import type { Dataset, ResearchKind } from "@/types/api";

const STATES: Record<Dataset["status"], { label: string; tone: Tone }> = {
  checking: { label: "Checking", tone: "info" },
  ready: { label: "Ready", tone: "ok" },
  invalid: { label: "Has errors", tone: "critical" },
  failed: { label: "Check failed", tone: "critical" },
};
const SPLIT_KEYS = ["train", "val", "test"] as const;

/** Registers a folder, or edits what is written about a version. */
function DatasetDialog({ dataset, onClose, onSaved }: { dataset?: Dataset; onClose: () => void; onSaved: (d: Dataset) => void }) {
  const folders = useQuery({ queryKey: ["dataset-folders"], queryFn: () => api<{ name: string; kind: ResearchKind | null }[]>("/datasets/folders"), enabled: !dataset, staleTime: 0 });
  const [folder, setFolder] = useState("");
  const [name, setName] = useState("");
  const [license, setLicense] = useState(dataset?.license ?? "");
  const [source, setSource] = useState(dataset?.source ?? "");
  const [description, setDescription] = useState(dataset?.description ?? "");
  const [problem, setProblem] = useState<string | null>(null);
  const save = useAction({
    run: () => dataset
      ? api<Dataset>(`/datasets/${dataset.id}`, { method: "PATCH", body: { license, source, description } })
      : api<Dataset>("/datasets", { method: "POST", body: { folder, name, license, source, description } }),
    refresh: ["datasets", "audit"],
    success: dataset ? "Dataset saved" : "Dataset registered",
    onSuccess: (d) => { onClose(); onSaved(d); },
    quiet: true,
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const issue = !dataset && !folder ? "Choose a folder." : !dataset && !name.trim() ? "Enter a name." : !license.trim() ? "Enter the licence. Write “Unknown” if you do not know it." : null;
    setProblem(issue);
    if (!issue) save.mutate();
  };
  return (
    <Dialog open onClose={onClose} title={dataset ? `Edit ${dataset.name}, version ${dataset.version}` : "Register dataset"} description={dataset ? undefined : "Put the files in a folder below storage/datasets on the server first. They are checked, but never changed."}>
      <form method="post" noValidate onSubmit={submit} className="space-y-4">
        <FormError>{problem ?? save.error?.message}</FormError>
        {!dataset && (
          <>
            <Field label="Folder" hint={folders.data && !folders.data.length ? "There are no folders yet." : undefined}>
              {(p) => (
                <Select {...p} value={folder} onChange={(e) => setFolder(e.target.value)}>
                  <option value="">Choose a folder</option>
                  {folders.data?.map((f) => <option key={f.name} value={f.name}>{f.name} ({f.kind ? KINDS[f.kind].toLowerCase() : "unknown format"})</option>)}
                </Select>
              )}
            </Field>
            <Field label="Name" hint="A name that exists already gets the next version.">{(p) => <Input {...p} value={name} maxLength={80} autoComplete="off" onChange={(e) => setName(e.target.value)} />}</Field>
          </>
        )}
        <Field label="Licence" hint="Many public datasets are for research only.">{(p) => <Input {...p} value={license} maxLength={300} onChange={(e) => setLicense(e.target.value)} />}</Field>
        <Field label="Source">{(p) => <Input {...p} value={source} maxLength={300} onChange={(e) => setSource(e.target.value)} />}</Field>
        <Field label="Description">{(p) => <Textarea {...p} rows={3} value={description} maxLength={2000} onChange={(e) => setDescription(e.target.value)} />}</Field>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={save.isPending}>{dataset ? "Save dataset" : "Register dataset"}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function Details({ dataset }: { dataset: Dataset }) {
  const { can, workspace } = useMe();
  const [editing, setEditing] = useState(false);
  const [removing, setRemoving] = useState(false);
  const remove = useAction({ run: () => api(`/datasets/${dataset.id}`, { method: "DELETE" }), refresh: ["datasets", "audit"], success: "Dataset removed", onSuccess: () => setRemoving(false) });
  const splits = dataset.statistics.splits;
  const classes = [...new Set(SPLIT_KEYS.flatMap((s) => Object.keys(splits?.[s]?.classes ?? {})))].sort();
  const sequences = splits ? SPLIT_KEYS.flatMap((s) => (splits[s].sequences ?? []).map((q) => ({ ...q, split: s }))) : [];
  return (
    <Panel
      title={`${dataset.name}, version ${dataset.version}`}
      actions={can("research.manage") && <div className="flex gap-2"><Button onClick={() => setEditing(true)}>Edit</Button><Button onClick={() => setRemoving(true)} className="text-critical">Remove</Button></div>}
    >
      <div className="space-y-5 p-4">
        {dataset.description && <p className="max-w-[70ch] whitespace-pre-wrap">{dataset.description}</p>}
        {dataset.error && <FormError>{dataset.error}</FormError>}
        {dataset.problems.length > 0 && (
          <div>
            <h3 className="mb-1 text-[13px] font-medium">{dataset.errors} errors, {dataset.warnings} warnings</h3>
            <ul className="space-y-1">{dataset.problems.map((p, i) => <li key={i}><Status tone={p.level === "error" ? "critical" : "medium"}>{p.level === "error" ? "Error" : "Warning"}</Status> <span className="ml-1 break-words">{p.text}</span></li>)}</ul>
          </div>
        )}
        <Facts items={[["Folder", dataset.folder], ["Licence", dataset.license], ["Source", dataset.source || "Not given"], ["Registered", `${formatDateTime(dataset.created_at, workspace.timezone)} by ${dataset.author_label}`], ["Checksum", <code key="c" className="text-[13px]">{dataset.checksum.slice(0, 16) || "None"}</code>], ...(dataset.statistics.median_box_share ? [["Usual size of a box", `${(dataset.statistics.median_box_share * 100).toFixed(1)}% of the picture`] as [string, string]] : [])]} />
      </div>
      {splits && (
        <Table head={["Part", dataset.statistics.unit ?? "Items", ...(classes.length ? classes : ["Labels"])]}>
          {SPLIT_KEYS.map((s) => (
            <tr key={s} className="tabular-nums">
              <Cell className="font-medium">{SPLITS[s]}</Cell>
              <Cell>{splits[s].items || "None"}</Cell>
              {classes.length ? classes.map((c) => <Cell key={c}>{splits[s].classes[c] ?? 0}</Cell>) : <Cell>0</Cell>}
            </tr>
          ))}
        </Table>
      )}
      {sequences.length > 0 && (
        <div className="border-t border-line">
          <Table head={["Video", "Part", "Pictures", "Per second", "People", "Labels"]}>
            {sequences.map((q) => <tr key={q.name} className="tabular-nums"><Cell className="font-medium">{q.name}</Cell><Cell>{SPLITS[q.split]}</Cell><Cell>{q.pictures}</Cell><Cell>{q.frame_rate}</Cell><Cell>{q.objects}</Cell><Cell>{q.annotations}</Cell></tr>)}
          </Table>
        </div>
      )}
      {editing && <DatasetDialog dataset={dataset} onClose={() => setEditing(false)} onSaved={() => undefined} />}
      <ConfirmDialog open={removing} title={`Remove ${dataset.name}, version ${dataset.version}?`} description="Only the entry is removed. The files stay in their folder. A version that experiments used cannot be removed." confirm="Remove dataset" busy={remove.isPending} onConfirm={() => remove.mutate()} onClose={() => setRemoving(false)} />
    </Panel>
  );
}

export default function DatasetsPage() {
  const { can } = useMe();
  const datasets = useDatasets();
  const [adding, setAdding] = useState(false);
  const [chosen, setChosen] = useState<string | null>(null);
  const add = can("research.manage") && <Button variant="primary" onClick={() => setAdding(true)}>Register dataset</Button>;
  return (
    <>
      <title>Dataset Management · IntelliGuard X</title>
      <PageHeader title="Dataset Management" description="Labelled data for measuring models. Every version is checked, and training and test data must not mix." actions={datasets.data?.length ? add : undefined} />
      <QueryView query={datasets}>
        {(items) => {
          if (!items.length) return <Panel><Empty title="No datasets yet" action={add}>Put labelled pictures, videos or movements in a folder on the server, then register it here.</Empty></Panel>;
          const current = items.find((d) => d.id === chosen) ?? items[0]!;
          return (
            <div className="space-y-4">
              <Panel>
                <Table head={["Name", "Type", "Training", "Validation", "Test", "Licence", "State"]}>
                  {items.map((d) => (
                    <tr key={d.id} className={d === current ? "bg-raised/50" : undefined}>
                      <Cell><button type="button" aria-pressed={d === current} onClick={() => setChosen(d.id)} className="text-left font-medium text-info hover:underline">{d.name}, version {d.version}</button></Cell>
                      <Cell>{d.kind ? KINDS[d.kind] : "Unknown"}</Cell>
                      {SPLIT_KEYS.map((s) => <Cell key={s} className="tabular-nums">{d.statistics.splits?.[s]?.items ?? 0}</Cell>)}
                      <Cell className="max-w-60 truncate" title={d.license}>{d.license}</Cell>
                      <Cell><Status tone={STATES[d.status].tone}>{STATES[d.status].label}{d.status === "checking" && d.progress !== null && `, ${Math.round(d.progress * 100)}%`}</Status></Cell>
                    </tr>
                  ))}
                </Table>
              </Panel>
              <Details key={current.id} dataset={current} />
            </div>
          );
        }}
      </QueryView>
      {adding && <DatasetDialog onClose={() => setAdding(false)} onSaved={(d) => setChosen(d.id)} />}
    </>
  );
}
