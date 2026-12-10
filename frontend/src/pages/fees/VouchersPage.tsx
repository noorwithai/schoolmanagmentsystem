import * as Tabs from "@radix-ui/react-tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BellRing, CalendarRange, Download, FilePlus2, Gavel, Printer, Save, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { InstallmentsDialog } from "@/components/fees/FeeDialogs";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, CardHeader, CardTitle, Field, Input, PageHeader, Select, Skeleton } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg, useClasses, useSectionOptions } from "@/lib/hooks";
import { currentPeriod, fmtDate, isoToday, money, titleCase } from "@/lib/utils";

const tabCls = "border-b-2 border-transparent px-3 py-2 text-sm text-muted data-[state=active]:border-primary data-[state=active]:font-medium data-[state=active]:text-primary";
const STATUS_TONE: Record<string, any> = { unpaid: "danger", partial: "warning", paid: "success", cancelled: "neutral" };

export default function VouchersPage() {
  const { can } = useAuth();
  return (
    <>
      <PageHeader title="Fee vouchers" subtitle="Generate monthly vouchers, print them in bulk and track payment status" />
      <Tabs.Root defaultValue="list">
        <Tabs.List className="mb-4 flex gap-1 border-b border-border">
          <Tabs.Trigger value="list" className={tabCls}>Vouchers</Tabs.Trigger>
          <Tabs.Trigger value="structure" className={tabCls}>Fee structure</Tabs.Trigger>
          <Tabs.Trigger value="collection" className={tabCls}>Collection report</Tabs.Trigger>
        </Tabs.List>
        <Tabs.Content value="list"><VoucherList /></Tabs.Content>
        <Tabs.Content value="structure"><Structure editable={can("fees.edit")} /></Tabs.Content>
        <Tabs.Content value="collection"><Collection /></Tabs.Content>
      </Tabs.Root>
    </>
  );
}

function VoucherList() {
  const { me, can } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const qc = useQueryClient();
  const nav = useNavigate();
  const { options } = useSectionOptions();
  const [period, setPeriod] = useState(currentPeriod());
  const [status, setStatus] = useState("");
  const [section, setSection] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [genOpen, setGenOpen] = useState(false);
  const [cancel, setCancel] = useState<any>(null);
  const [finesOpen, setFinesOpen] = useState(false);
  const [plan, setPlan] = useState<any>(null);
  const params = new URLSearchParams({ page: String(page), page_size: "50", ...(period && { period }), ...(status && { status }), ...(section && { section_id: section }), ...(q && { q }) });
  const { data, isLoading } = useQuery({ queryKey: ["invoices", params.toString()], queryFn: () => api<{ items: any[]; total: number }>(`/fees/invoices?${params}`), placeholderData: (p) => p });
  const refresh = () => { qc.invalidateQueries({ queryKey: ["invoices"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); };

  return (
    <>
      <div className="mb-4 flex flex-wrap items-end gap-2">
        <Field label="Month"><Input type="month" className="w-40" value={period} onChange={(e) => { setPeriod(e.target.value); setPage(1); }} /></Field>
        <Field label="Section"><Select className="w-44" value={section} onChange={(e) => { setSection(e.target.value); setPage(1); }}>
          <option value="">All</option>{options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</Select></Field>
        <Field label="Status"><Select className="w-32" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
          <option value="">All</option><option value="open">Open</option><option value="unpaid">Unpaid</option><option value="partial">Partial</option><option value="paid">Paid</option><option value="cancelled">Cancelled</option></Select></Field>
        <Field label="Search"><Input className="w-48" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} placeholder="Name, voucher no…" /></Field>
        <div className="ms-auto flex flex-wrap gap-2">
          {can("fees.edit") && <Button variant="outline" onClick={() => api<any>("/fees/reminders", { method: "POST" }).then((r) => toast.success(`${r.queued} reminders queued`)).catch((e) => toast.error(errMsg(e)))}><BellRing /> Queue reminders</Button>}
          {can("fees.edit") && <Button variant="outline" onClick={() => setFinesOpen(true)}><Gavel /> Apply late fines</Button>}
          {can("fees.print") && <Button variant="outline" disabled={!period} onClick={() => openFile(`/fees/vouchers.pdf?period=${period}${section ? `&section_id=${section}` : ""}`).catch((e) => toast.error(errMsg(e)))}><Printer /> Print all</Button>}
          {can("fees.create") && <Button onClick={() => setGenOpen(true)}><FilePlus2 /> Generate vouchers</Button>}
        </div>
      </div>
      <DataTable
        rows={data?.items} loading={isLoading} rowKey={(r) => r.id} total={data?.total} page={page} onPage={setPage} pageSize={50}
        onRowClick={(r) => nav(`/fees/students/${r.student_id}`)}
        columns={[
          { key: "no", header: "Voucher", cell: (r) => <span className="num text-xs">{r.invoice_no}</span> },
          { key: "st", header: "Student", cell: (r) => <div><p className="font-medium">{r.student_name}</p><p className="text-xs text-muted">{r.admission_no} · {r.section}</p></div>, sortValue: (r) => r.student_name },
          { key: "period", header: "Month", cell: (r) => <span className="num">{r.period}</span> },
          { key: "due", header: "Due", cell: (r) => <span className="num">{fmtDate(r.due_date)}</span>, sortValue: (r) => r.due_date },
          { key: "net", header: "Payable", align: "right", cell: (r) => money(Number(r.net_amount) + Number(r.fine_amount), cur), sortValue: (r) => Number(r.net_amount) },
          { key: "paid", header: "Paid", align: "right", cell: (r) => money(r.paid_amount, cur) },
          { key: "bal", header: "Balance", align: "right", cell: (r) => <b>{money(r.balance, cur)}</b>, sortValue: (r) => Number(r.balance) },
          { key: "st2", header: "Status", cell: (r) => <Badge tone={STATUS_TONE[r.status]}>{r.status}</Badge> },
          { key: "act", header: "", cell: (r) => (
            <div className="flex justify-end gap-1" onClick={(e) => e.stopPropagation()}>
              {(r.status === "unpaid" || r.status === "partial") && <Button size="icon-sm" variant="ghost" onClick={() => setPlan(r)} aria-label="Installments" title="Installments"><CalendarRange /></Button>}
              {can("fees.print") && <Button size="icon-sm" variant="ghost" onClick={() => openFile(`/fees/invoices/${r.id}/voucher.pdf`)} aria-label="Print voucher"><Printer /></Button>}
              {can("fees.approve") && r.status === "unpaid" && <Button size="icon-sm" variant="ghost" onClick={() => setCancel(r)} aria-label="Cancel voucher"><XCircle className="text-danger" /></Button>}
            </div>) },
        ]}
      />
      {plan && <InstallmentsDialog invoice={plan} editable={can("fees.edit")} onClose={() => setPlan(null)} onSaved={refresh} />}
      {genOpen && <GenerateDialog onClose={() => setGenOpen(false)} onDone={refresh} defaultPeriod={period || currentPeriod()} />}
      <ConfirmDialog open={!!cancel} onOpenChange={(o) => !o && setCancel(null)} danger requireReason title={`Cancel ${cancel?.invoice_no}?`} confirmLabel="Cancel voucher"
        message="Only unpaid vouchers can be cancelled. A cancellation entry is added to the student's ledger."
        onConfirm={async (reason) => { try { await api(`/fees/invoices/${cancel.id}/cancel`, { body: { reason } }); toast.success("Voucher cancelled"); refresh(); } catch (e) { toast.error(errMsg(e)); throw e; } }} />
      <ConfirmDialog open={finesOpen} onOpenChange={setFinesOpen} title="Apply late payment fines?" confirmLabel="Apply fines"
        message="Every overdue unpaid/partial voucher gets the daily late fee from Settings (capped at 30 days). Running it again on the same day changes nothing."
        onConfirm={async () => { try { const r = await api<any>("/fees/apply-fines", { body: { as_of: isoToday() } }); toast.success(`Fines updated on ${r.updated} vouchers (${money(r.total_fine, cur)})`); refresh(); } catch (e) { toast.error(errMsg(e)); throw e; } }} />
    </>
  );
}

function GenerateDialog({ onClose, onDone, defaultPeriod }: { onClose: () => void; onDone: () => void; defaultPeriod: string }) {
  const { data: classes } = useClasses();
  const [period, setPeriod] = useState(defaultPeriod);
  const [sel, setSel] = useState<Set<number>>(new Set());
  const [due, setDue] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<any>(null);
  return (
    <Dialog open onOpenChange={onClose} title="Generate monthly vouchers" size="lg"
      description="Students who already have a voucher for this month are skipped automatically, so running this twice never double-bills."
      footer={result ? <Button onClick={onClose}>Done</Button> : <Button loading={busy} onClick={async () => {
        setBusy(true);
        try {
          const r = await api<any>("/fees/invoices/generate", { body: { period, class_ids: sel.size ? [...sel] : null, due_date: due || null } });
          setResult(r); onDone();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Generate</Button>}>
      {result ? (
        <div className="space-y-1 text-sm">
          <p><b className="num">{result.created}</b> vouchers created totalling <b className="num">{money(result.total_amount)}</b>.</p>
          <p className="text-muted">{result.skipped_existing} skipped (already billed) · {result.no_fee_structure} skipped (no fee structure for their class).</p>
        </div>
      ) : (
        <div className="grid gap-4">
          <div className="grid grid-cols-2 gap-3">
            <Field label="Month" required><Input type="month" value={period} onChange={(e) => setPeriod(e.target.value)} /></Field>
            <Field label="Due date" hint="Default: the fee due day from Settings"><Input type="date" value={due} onChange={(e) => setDue(e.target.value)} /></Field>
          </div>
          <div>
            <p className="mb-2 text-xs font-medium text-muted">Classes (leave all unticked for the whole school)</p>
            <div className="grid grid-cols-2 gap-1 sm:grid-cols-4">
              {classes?.map((c) => (
                <label key={c.id} className="flex items-center gap-2 rounded px-2 py-1 text-sm hover:bg-surface-2">
                  <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={sel.has(c.id)} onChange={(e) => { const n = new Set(sel); e.target.checked ? n.add(c.id) : n.delete(c.id); setSel(n); }} /> {c.name}
                </label>
              ))}
            </div>
          </div>
        </div>
      )}
    </Dialog>
  );
}

function Structure({ editable }: { editable: boolean }) {
  const { me } = useAuth();
  const qc = useQueryClient();
  const { data: classes } = useClasses();
  const heads = useQuery({ queryKey: ["fee-heads"], queryFn: () => api<any[]>("/fees/heads") });
  const st = useQuery({ queryKey: ["fee-structures"], queryFn: () => api<{ classes: Record<string, Record<string, string>> }>("/fees/structures") });
  const [grid, setGrid] = useState<Record<string, Record<string, string>>>({});
  const [dirty, setDirty] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (st.data) { setGrid(structuredClone(st.data.classes)); setDirty(new Set()); } }, [st.data]);
  if (!heads.data || !classes) return <Skeleton className="h-64" />;
  const active = heads.data.filter((h) => h.is_active);
  const save = async () => {
    setBusy(true);
    try {
      for (const cid of dirty) {
        const lines = active.filter((h) => grid[cid]?.[h.id] !== undefined && grid[cid][h.id] !== "").map((h) => ({ fee_head_id: h.id, amount: grid[cid][h.id] }));
        await api("/fees/structures", { method: "PUT", body: { class_id: cid, lines } });
      }
      toast.success("Fee structure saved");
      qc.invalidateQueries({ queryKey: ["fee-structures"] });
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Card>
      <CardHeader>
        <div><CardTitle>Class-wise fee structure ({me?.school.currency})</CardTitle><p className="text-xs text-muted">Monthly heads are billed on monthly vouchers. Individual amounts can be overridden per student.</p></div>
        {editable && <Button onClick={save} loading={busy} disabled={!dirty.size}><Save /> Save changes</Button>}
      </CardHeader>
      <CardContent className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-xs text-muted"><tr><th className="pb-2 text-start font-medium">Class</th>{active.map((h) => <th key={h.id} className="px-1 pb-2 text-start font-medium">{h.name}<br /><span className="font-normal">{titleCase(h.frequency)}</span></th>)}</tr></thead>
          <tbody className="divide-y divide-border">
            {classes.map((c) => (
              <tr key={c.id}>
                <td className="py-1.5 pe-3 font-medium whitespace-nowrap">{c.name}</td>
                {active.map((h) => (
                  <td key={h.id} className="px-1">
                    <Input type="number" min={0} className="h-8 w-28" disabled={!editable} value={grid[c.id]?.[h.id] ?? ""}
                      onChange={(e) => { setGrid((g) => ({ ...g, [c.id]: { ...(g[c.id] ?? {}), [h.id]: e.target.value } })); setDirty((d) => new Set(d).add(c.id)); }} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </CardContent>
    </Card>
  );
}

function Collection() {
  const { me, can } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const [start, setStart] = useState(`${currentPeriod()}-01`);
  const [end, setEnd] = useState(isoToday());
  const { data, isLoading } = useQuery({ queryKey: ["collection", start, end], queryFn: () => api<any>(`/fees/reports/collection?start=${start}&end=${end}`) });
  return (
    <>
      <div className="mb-4 flex flex-wrap items-end gap-3 no-print">
        <Field label="From"><Input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
        <Field label="To"><Input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
        <div className="ms-auto flex gap-2">
          {can("fees.export") && <Button variant="outline" onClick={() => openFile(`/fees/reports/collection?start=${start}&end=${end}&format=xlsx`, { download: `fee_collection_${start}_${end}.xlsx` }).catch((e) => toast.error(errMsg(e)))}><Download /> Excel (all receipts)</Button>}
          <Button variant="outline" onClick={() => window.print()}><Printer /> Print</Button>
        </div>
      </div>
      {isLoading ? <Skeleton className="h-48" /> : data && (
        <div className="grid gap-4 lg:grid-cols-3">
          <Card className="p-4">
            <p className="text-xs text-muted">Total collected</p>
            <p className="num mt-1 text-2xl font-semibold">{money(data.total, cur)}</p>
            <ul className="mt-3 space-y-1 text-sm">
              {Object.entries(data.by_method).map(([m, v]) => <li key={m} className="flex justify-between"><span>{titleCase(m)}</span><span className="num">{money(v as string, cur)}</span></li>)}
            </ul>
          </Card>
          <Card className="lg:col-span-2">
            <CardHeader><CardTitle>Daily collection</CardTitle></CardHeader>
            <CardContent>
              <table className="w-full text-sm">
                <thead className="text-xs text-muted"><tr><th className="pb-2 text-start font-medium">Date</th><th className="text-end font-medium">Receipts</th><th className="text-end font-medium">Amount</th></tr></thead>
                <tbody className="divide-y divide-border">
                  {data.by_day.map((d: any) => <tr key={d.date}><td className="num py-1.5">{fmtDate(d.date)}</td><td className="num text-end">{d.count}</td><td className="num text-end">{money(d.amount, cur)}</td></tr>)}
                </tbody>
              </table>
              {data.by_day.length === 0 && <p className="py-4 text-center text-sm text-muted">No collections in this period.</p>}
            </CardContent>
          </Card>
        </div>
      )}
    </>
  );
}
