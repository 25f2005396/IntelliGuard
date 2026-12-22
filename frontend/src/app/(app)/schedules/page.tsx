"use client";
import { Plus, X } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Cell, Empty, PageHeader, Panel, QueryView, Table } from "@/components/ui/display";
import { Field, FormError, Input, Select } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useMe } from "@/hooks/use-me";
import { useSchedules } from "@/hooks/use-rules";
import { api } from "@/lib/api";
import { DAYS, describeWindow } from "@/lib/schedule";
import type { Schedule, ScheduleException, TimeWindow } from "@/types/api";

function ScheduleDialog({ schedule, onClose }: { schedule?: Schedule; onClose: () => void }) {
  const { workspace } = useMe();
  const [name, setName] = useState(schedule?.name ?? "");
  const [windows, setWindows] = useState<TimeWindow[]>(schedule?.windows ?? [{ days: [0, 1, 2, 3, 4], start: "18:00", end: "08:00" }]);
  const [exceptions, setExceptions] = useState<ScheduleException[]>(schedule?.exceptions ?? []);
  const [problem, setProblem] = useState<string | null>(null);
  const change = <T,>(list: T[], index: number, patch: Partial<T>) => list.map((item, i) => (i === index ? { ...item, ...patch } : item));
  const save = useAction({
    run: () => {
      const body = { name, windows, exceptions };
      return schedule ? api(`/schedules/${schedule.id}`, { method: "PUT", body }) : api("/schedules", { method: "POST", body });
    },
    refresh: ["rules", "audit"],
    success: "Schedule saved",
    onSuccess: onClose,
    quiet: true,
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const issue = !name.trim()
      ? "Enter a name."
      : windows.some((w) => !w.days.length)
        ? "Choose at least one day for each time window."
        : windows.some((w) => !w.start || !w.end)
          ? "Enter a start and an end for each time window."
          : exceptions.some((x) => !x.date)
            ? "Choose a date for each exception."
            : null;
    setProblem(issue);
    if (!issue) save.mutate();
  };
  return (
    <Dialog open onClose={onClose} title={schedule ? "Edit schedule" : "Add schedule"} description={`Times are in ${workspace.timezone.replaceAll("_", " ")}.`}>
      <form method="post" noValidate onSubmit={submit} className="space-y-5">
        <FormError>{problem ?? save.error?.message}</FormError>
        <Field label="Name">{(p) => <Input {...p} value={name} maxLength={80} autoComplete="off" onChange={(e) => setName(e.target.value)} />}</Field>
        <section aria-label="Active times" className="space-y-3">
          <h3 className="text-[13px] font-medium">Active times</h3>
          {windows.map((window, i) => (
            <fieldset key={i} className="space-y-2 rounded-md border border-line p-3">
              <legend className="sr-only">Time window {i + 1}</legend>
              <div role="group" aria-label="Days" className="flex flex-wrap gap-1">
                {DAYS.map((day, number) => (
                  <Button
                    key={day}
                    aria-pressed={window.days.includes(number)}
                    onClick={() => setWindows((w) => change(w, i, { days: window.days.includes(number) ? window.days.filter((d) => d !== number) : [...window.days, number].sort() }))}
                    className="px-2 text-muted aria-pressed:border-ink aria-pressed:text-ink"
                  >
                    {day}
                  </Button>
                ))}
              </div>
              <div className="flex items-center gap-2">
                <Input type="time" aria-label="From" value={window.start} onChange={(e) => setWindows((w) => change(w, i, { start: e.target.value }))} />
                to
                <Input type="time" aria-label="Until" value={window.end} onChange={(e) => setWindows((w) => change(w, i, { end: e.target.value }))} />
                <Button variant="ghost" size="icon" aria-label={`Remove time window ${i + 1}`} onClick={() => setWindows((w) => w.toSpliced(i, 1))}><X /></Button>
              </div>
              {window.start && window.end && window.end <= window.start && (
                <p className="text-[13px] text-muted">{window.end === window.start ? "The whole day." : "Ends on the following day."}</p>
              )}
            </fieldset>
          ))}
          <Button onClick={() => setWindows((w) => [...w, { days: [5, 6], start: "00:00", end: "00:00" }])}><Plus aria-hidden /> Add time window</Button>
        </section>
        <section aria-label="Holidays and exceptions" className="space-y-3">
          <h3 className="text-[13px] font-medium">Holidays and exceptions</h3>
          {exceptions.map((exception, i) => (
            <fieldset key={i} className="grid grid-cols-[1fr_1fr_auto] gap-2 rounded-md border border-line p-3">
              <legend className="sr-only">Exception {i + 1}</legend>
              <Input type="date" aria-label="Date" value={exception.date} onChange={(e) => setExceptions((x) => change(x, i, { date: e.target.value }))} />
              <Input aria-label="Reason" placeholder="Reason" maxLength={80} value={exception.name} onChange={(e) => setExceptions((x) => change(x, i, { name: e.target.value }))} />
              <Button variant="ghost" size="icon" aria-label={`Remove exception ${i + 1}`} onClick={() => setExceptions((x) => x.toSpliced(i, 1))}><X /></Button>
              <Select aria-label="On this date" value={String(exception.active)} onChange={(e) => setExceptions((x) => change(x, i, { active: e.target.value === "true" }))} className="col-span-2">
                <option value="true">Active all day</option>
                <option value="false">Not active</option>
              </Select>
            </fieldset>
          ))}
          <Button onClick={() => setExceptions((x) => [...x, { date: "", name: "", active: true }])}><Plus aria-hidden /> Add exception</Button>
        </section>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={save.isPending}>Save schedule</Button>
        </div>
      </form>
    </Dialog>
  );
}

export default function SchedulesPage() {
  const { can, workspace } = useMe();
  const editable = can("zones.manage");
  const schedules = useSchedules();
  const [open, setOpen] = useState<{ edit?: Schedule } | null>(null);
  const [removing, setRemoving] = useState<Schedule | null>(null);
  const remove = useAction<Schedule>({
    run: ({ id }) => api(`/schedules/${id}`, { method: "DELETE" }),
    refresh: ["rules", "audit"],
    success: "Schedule removed",
    onSuccess: () => setRemoving(null),
  });
  const add = editable && <Button variant="primary" onClick={() => setOpen({})}>Add schedule</Button>;
  return (
    <>
      <title>Schedules · IntelliGuard X</title>
      <PageHeader
        title="Schedules"
        description={`Decide when zones and boundaries report. Times are in ${workspace.timezone.replaceAll("_", " ")}.`}
        actions={schedules.data?.length ? add : undefined}
      />
      <Panel>
        <QueryView query={schedules}>
          {(items) =>
            items.length ? (
              <Table head={["Name", "Active", "Exceptions", ""]}>
                {items.map((schedule) => (
                  <tr key={schedule.id}>
                    <Cell className="font-medium">{schedule.name}</Cell>
                    <Cell>{schedule.windows.map((w, i) => <span key={i} className="block whitespace-nowrap">{describeWindow(w)}</span>)}</Cell>
                    <Cell className="text-muted">{schedule.exceptions.length || "None"}</Cell>
                    <Cell>
                      {editable && (
                        <div className="flex justify-end gap-2">
                          <Button aria-label={`Edit ${schedule.name}`} onClick={() => setOpen({ edit: schedule })}>Edit</Button>
                          <Button aria-label={`Remove ${schedule.name}`} onClick={() => setRemoving(schedule)} className="text-critical">Remove</Button>
                        </div>
                      )}
                    </Cell>
                  </tr>
                ))}
              </Table>
            ) : (
              <Empty title="No schedules yet" action={add}>Without a schedule, zones and boundaries always report.</Empty>
            )
          }
        </QueryView>
      </Panel>
      {open && <ScheduleDialog schedule={open.edit} onClose={() => setOpen(null)} />}
      <ConfirmDialog
        open={!!removing}
        title={`Remove ${removing?.name}?`}
        description="A schedule that is still in use cannot be removed."
        confirm="Remove schedule"
        busy={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing)}
        onClose={() => setRemoving(null)}
      />
    </>
  );
}
