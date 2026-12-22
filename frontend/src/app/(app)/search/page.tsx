"use client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { EventTable } from "@/components/event-table";
import { IncidentTable } from "@/components/incident-table";
import { Button } from "@/components/ui/button";
import { Cell, Empty, PageHeader, Pagination, Panel, QueryView, Table } from "@/components/ui/display";
import { Input } from "@/components/ui/form";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { SearchFilters, SearchResult } from "@/types/api";

const EXAMPLES = [
  "Restricted zone entries yesterday",
  "People entering a zone after 10 PM",
  "Cameras that recorded loitering events",
  "Open incidents with high priority",
  "Events with available video evidence",
];
const NAMES = { events: "events", incidents: "incidents", cameras: "cameras" } as const;

function Results({ result, onChange, onPage }: { result: SearchResult; onChange: (filters: SearchFilters) => void; onPage: (page: number) => void }) {
  const { can, workspace } = useMe();
  const { filters } = result;
  const without = (field: keyof SearchFilters): SearchFilters => ({ ...filters, [field]: Array.isArray(filters[field]) && field !== "hours" ? [] : null });
  return (
    <Panel>
      <div className="space-y-2 border-b border-line px-4 py-3">
        <div className="flex flex-wrap items-center gap-2" role="group" aria-label="What was searched for">
          <span>Searching for {NAMES[filters.target]}</span>
          {result.understood.map(({ field, text }) => (
            <button key={field} type="button" aria-label={`Remove filter: ${text}`} onClick={() => onChange(without(field))} className="inline-flex h-7 items-center gap-1.5 rounded-md border border-line-strong/60 px-2 text-[13px] hover:bg-raised">
              {text}
              <X aria-hidden className="size-3.5 text-muted" />
            </button>
          ))}
          {!result.understood.length && !result.problems.length && <span className="text-muted">without any filter</span>}
        </div>
        {result.is_limited && <p className="text-[13px] text-medium">More records match than can be searched at once. Older ones are missing. Add a time.</p>}
      </div>
      {result.problems.length > 0 ? (
        <Empty title="Part of the question is unclear">{result.problems.join(" ")} Nothing was searched, so that the results do not mislead.</Empty>
      ) : result.total === 0 ? (
        <Empty title="Nothing was recorded that matches">Remove a filter above, or ask in other words.</Empty>
      ) : (
        <>
          {filters.target === "events" && <EventTable events={result.events} />}
          {filters.target === "incidents" && <IncidentTable incidents={result.incidents} />}
          {filters.target === "cameras" && (
            <Table head={["Camera", "Matching events", "Last one"]}>
              {result.cameras.map((c) => (
                <tr key={c.camera_id ?? c.camera_name}>
                  <Cell>{c.camera_id && can("cameras.view") ? <Link href={`/cameras/${c.camera_id}`} className="font-medium hover:underline">{c.camera_name}</Link> : c.camera_name}</Cell>
                  <Cell className="tabular-nums">{c.events}</Cell>
                  <Cell className="font-mono text-[13px] text-muted">{formatDateTime(c.last_event_at, workspace.timezone)}</Cell>
                </tr>
              ))}
            </Table>
          )}
          <Pagination page={result.page} pageSize={result.page_size} total={result.total} onChange={onPage} />
        </>
      )}
    </Panel>
  );
}

export default function SearchPage() {
  const [text, setText] = useState("");
  const [asked, setAsked] = useState<{ text?: string; filters?: SearchFilters; page: number } | null>(null);
  const query = useQuery({
    queryKey: ["search", asked],
    queryFn: () => api<SearchResult>("/intelligence/search", { method: "POST", body: asked }),
    enabled: !!asked,
    placeholderData: keepPreviousData,
  });
  const ask = (question: string) => {
    setText(question);
    if (question.trim()) setAsked({ text: question.trim(), page: 1 });
  };
  return (
    <>
      <title>Search · IntelliGuard X</title>
      <PageHeader title="Search" description="Ask in plain English. The question becomes filters that you can see and remove, and only stored records are shown." />
      <form
        role="search"
        className="mb-4 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          ask(text);
        }}
      >
        <Input type="search" aria-label="Question" maxLength={300} placeholder="Show people entering the laboratory after 10 PM" value={text} onChange={(e) => setText(e.target.value)} />
        <Button type="submit" variant="primary" className="h-9" disabled={!text.trim()}>Search</Button>
      </form>
      {asked ? (
        <QueryView query={query} rows={8}>
          {(result) => <Results result={result} onChange={(filters) => setAsked({ filters, page: 1 })} onPage={(page) => setAsked({ filters: result.filters, page })} />}
        </QueryView>
      ) : (
        <Panel title="Examples">
          <ul className="divide-y divide-line">
            {EXAMPLES.map((example) => (
              <li key={example}><button type="button" onClick={() => ask(example)} className="w-full px-4 py-2.5 text-left hover:bg-raised">{example}</button></li>
            ))}
          </ul>
        </Panel>
      )}
    </>
  );
}
