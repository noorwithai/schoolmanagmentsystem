import * as Tabs from "@radix-ui/react-tabs";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { DataTable } from "@/components/ui/data-table";
import { Badge, Field, Input, PageHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { titleCase } from "@/lib/utils";

const tabCls = "border-b-2 border-transparent px-3 py-2 text-sm text-muted data-[state=active]:border-primary data-[state=active]:font-medium data-[state=active]:text-primary";

export default function AuditPage() {
  const [page, setPage] = useState(1);
  const [lpage, setLpage] = useState(1);
  const [entity, setEntity] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const params = new URLSearchParams({ page: String(page), page_size: "50", ...(entity && { entity_type: entity }), ...(start && { start }), ...(end && { end }) });
  const logs = useQuery({ queryKey: ["audit", params.toString()], queryFn: () => api<{ items: any[]; total: number }>(`/audit-logs?${params}`), placeholderData: (p) => p });
  const logins = useQuery({ queryKey: ["logins", lpage], queryFn: () => api<{ items: any[]; total: number }>(`/login-activity?page=${lpage}&page_size=50`) });
  return (
    <>
      <PageHeader title="Audit log" subtitle="Every change, who made it and when. Entries cannot be edited or deleted from the application." />
      <Tabs.Root defaultValue="changes">
        <Tabs.List className="mb-4 flex gap-1 border-b border-border">
          <Tabs.Trigger value="changes" className={tabCls}>Changes</Tabs.Trigger>
          <Tabs.Trigger value="logins" className={tabCls}>Sign-in activity</Tabs.Trigger>
        </Tabs.List>
        <Tabs.Content value="changes">
          <div className="mb-4 flex flex-wrap gap-3">
            <Field label="Entity"><Input className="w-48" placeholder="student, fee_payment…" value={entity} onChange={(e) => { setEntity(e.target.value.trim()); setPage(1); }} /></Field>
            <Field label="From"><Input type="date" value={start} onChange={(e) => { setStart(e.target.value); setPage(1); }} /></Field>
            <Field label="To"><Input type="date" value={end} onChange={(e) => { setEnd(e.target.value); setPage(1); }} /></Field>
          </div>
          <DataTable rows={logs.data?.items} loading={logs.isLoading} rowKey={(r) => r.id} total={logs.data?.total} page={page} onPage={setPage} pageSize={50} dense
            columns={[
              { key: "at", header: "When", cell: (r) => <span className="num whitespace-nowrap text-xs">{new Date(r.at).toLocaleString()}</span> },
              { key: "u", header: "User", cell: (r) => r.user ?? "System" },
              { key: "a", header: "Action", cell: (r) => <Badge tone="primary">{r.action}</Badge> },
              { key: "e", header: "Entity", cell: (r) => <span className="text-xs">{titleCase(r.entity_type)} {r.entity_id && `#${r.entity_id}`}</span> },
              { key: "s", header: "Summary", cell: (r) => <div className="max-w-xl"><p>{r.summary}</p>{r.changes && <p className="mt-0.5 break-all text-xs text-muted">{Object.entries(r.changes).map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join(" · ")}</p>}</div> },
              { key: "ip", header: "IP", cell: (r) => <span className="num text-xs text-muted">{r.ip}</span> },
            ]} />
        </Tabs.Content>
        <Tabs.Content value="logins">
          <DataTable rows={logins.data?.items} loading={logins.isLoading} rowKey={(r) => `${r.at}${r.username}`} total={logins.data?.total} page={lpage} onPage={setLpage} pageSize={50} dense
            columns={[
              { key: "at", header: "When", cell: (r) => <span className="num text-xs">{new Date(r.at).toLocaleString()}</span> },
              { key: "u", header: "Username", cell: (r) => r.username },
              { key: "s", header: "Result", cell: (r) => <Badge tone={r.success ? "success" : "danger"}>{r.success ? "Success" : titleCase(r.reason ?? "failed")}</Badge> },
              { key: "ip", header: "IP", cell: (r) => <span className="num text-xs">{r.ip}</span> },
            ]} />
        </Tabs.Content>
      </Tabs.Root>
    </>
  );
}
