import * as Tabs from "@radix-ui/react-tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, CalendarPlus, Pencil, Plus, Undo2, X } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { ApplyLeaveDialog, BalanceCards, LeaveStatus } from "@/components/staff/LeaveDialogs";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, Empty, Field, Input, PageHeader, Select, Textarea } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";
import { useEmployees, useLeaveTypes, type BalanceT, type LeaveT, type LeaveTypeT } from "@/lib/staff";
import { fmtDate } from "@/lib/utils";
import { tabCls } from "@/pages/exams/ExamDetailPage";

type Mine = { employee: { id: number; full_name: string; employee_no: string } | null; balances: BalanceT[]; items: LeaveT[] };

export default function LeavePage() {
  const { can } = useAuth();
  const mine = useQuery({ queryKey: ["leave-mine"], queryFn: () => api<Mine>("/leave/mine") });
  const canAll = can("employees.view");
  const pending = useQuery({ queryKey: ["leave", "pending-count"], queryFn: () => api<{ pending: number }>("/leave?page_size=1"), enabled: canAll });
  const hasOwn = !!mine.data?.employee;
  const tabs = [...(hasOwn ? ["mine"] : []), ...(canAll ? ["all"] : []), ...(can("employees.approve") ? ["types"] : [])];
  if (mine.isLoading) return null;
  if (!tabs.length) return <Empty title="No leave records" hint="Your login is not linked to an employee record. Ask the administrator to link it on your staff profile." />;
  return (
    <>
      <PageHeader title="Leave" subtitle="Applications, approval and balances. Approved leave is written to staff attendance and payroll." />
      <Tabs.Root defaultValue={canAll && (pending.data?.pending ?? 0) > 0 ? "all" : tabs[0]}>
        <Tabs.List className="mb-4 flex gap-1 overflow-x-auto border-b border-border">
          {tabs.map((t) => (
            <Tabs.Trigger key={t} value={t} className={tabCls}>
              {t === "mine" ? "My leave" : t === "all" ? <>Requests{(pending.data?.pending ?? 0) > 0 && <Badge tone="warning" className="ml-1.5">{pending.data?.pending}</Badge>}</> : "Leave types"}
            </Tabs.Trigger>
          ))}
        </Tabs.List>
        {hasOwn && <Tabs.Content value="mine"><MyLeave data={mine.data!} /></Tabs.Content>}
        {canAll && <Tabs.Content value="all"><AllLeave /></Tabs.Content>}
        {can("employees.approve") && <Tabs.Content value="types"><LeaveTypes /></Tabs.Content>}
      </Tabs.Root>
    </>
  );
}

function useLeaveRefresh() {
  const qc = useQueryClient();
  return () => {
    for (const k of [["leave"], ["leave-mine"], ["employee-leave"], ["employee-profile"]]) qc.invalidateQueries({ queryKey: k });
  };
}

function MyLeave({ data }: { data: Mine }) {
  const refresh = useLeaveRefresh();
  const [apply, setApply] = useState(false);
  const [withdraw, setWithdraw] = useState<LeaveT | null>(null);
  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted">{data.employee!.full_name} · <span className="num">{data.employee!.employee_no}</span> · balances for this academic session</p>
        <Button onClick={() => setApply(true)}><CalendarPlus /> Apply for leave</Button>
      </div>
      <BalanceCards balances={data.balances} />
      <DataTable rows={data.items} rowKey={(r) => r.id} empty="You have not applied for leave yet"
        columns={[
          { key: "no", header: "No.", cell: (r) => <span className="num text-xs">{r.leave_no}</span> },
          { key: "type", header: "Type", cell: (r) => r.leave_type },
          { key: "dates", header: "Dates", cell: (r) => <span className="num">{fmtDate(r.start_date)}{r.end_date !== r.start_date && ` – ${fmtDate(r.end_date)}`}</span>, sortValue: (r) => r.start_date },
          { key: "days", header: "Days", align: "right", cell: (r) => <span className="num">{r.days}</span> },
          { key: "reason", header: "Reason", cell: (r) => <span className="line-clamp-2 max-w-72 text-sm">{r.reason}</span> },
          { key: "st", header: "Status", cell: (r) => <LeaveStatus l={r} /> },
          { key: "act", header: "", align: "right", cell: (r) => r.status === "pending" && <Button size="sm" variant="ghost" onClick={() => setWithdraw(r)}><Undo2 /> Withdraw</Button> },
        ]} />
      {apply && <ApplyLeaveDialog balances={data.balances} onClose={() => setApply(false)} onDone={refresh} />}
      <ConfirmDialog open={!!withdraw} onOpenChange={(o) => !o && setWithdraw(null)} title="Withdraw request"
        message={withdraw && `Withdraw ${withdraw.leave_no} (${withdraw.days} day(s))?`} confirmLabel="Withdraw"
        onConfirm={async () => {
          try { await api(`/leave/${withdraw!.id}/cancel`, { body: {} }); toast.success("Request withdrawn"); refresh(); }
          catch (e) { toast.error(errMsg(e)); throw e; }
        }} />
    </div>
  );
}

function AllLeave() {
  const { can } = useAuth();
  const refresh = useLeaveRefresh();
  const [status, setStatus] = useState("pending");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [forEmp, setForEmp] = useState<string>("");
  const [applyFor, setApplyFor] = useState(false);
  const [act, setAct] = useState<{ kind: "approve" | "reject" | "cancel"; l: LeaveT } | null>(null);
  const emps = useEmployees(can("employees.edit"));
  const { data, isLoading } = useQuery({
    queryKey: ["leave", status, q, page],
    queryFn: () => api<{ items: LeaveT[]; total: number; pending: number }>(`/leave?page=${page}&page_size=25${status ? `&status=${status}` : ""}${q ? `&q=${encodeURIComponent(q)}` : ""}`),
  });
  const emp = emps.data?.find((e) => String(e.id) === forEmp);
  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Select className="w-40" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }} aria-label="Status">
          <option value="pending">Pending</option><option value="approved">Approved</option><option value="rejected">Rejected</option><option value="cancelled">Cancelled</option><option value="">All</option>
        </Select>
        <Input className="w-60" placeholder="Name or leave number…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
        {can("employees.edit") && (
          <div className="ml-auto flex gap-2">
            <Select className="w-56" value={forEmp} onChange={(e) => setForEmp(e.target.value)} aria-label="Employee">
              <option value="">Record leave for…</option>
              {emps.data?.map((e) => <option key={e.id} value={e.id}>{e.full_name} ({e.employee_no})</option>)}
            </Select>
            <Button variant="outline" disabled={!emp} onClick={() => setApplyFor(true)}><Plus /> Record</Button>
          </div>
        )}
      </div>
      <DataTable rows={data?.items} loading={isLoading} rowKey={(r) => r.id} total={data?.total} page={page} onPage={setPage} pageSize={25}
        empty={status === "pending" ? "No requests waiting for a decision" : "No leave records"}
        columns={[
          { key: "no", header: "No.", cell: (r) => <span className="num text-xs">{r.leave_no}</span> },
          { key: "emp", header: "Employee", cell: (r) => <Link to={`/staff/${r.employee_id}`} className="hover:underline"><p className="font-medium">{r.employee_name}</p><p className="text-xs text-muted">{r.designation}</p></Link> },
          { key: "type", header: "Type", cell: (r) => <>{r.leave_type}{!r.is_paid && <Badge className="ml-1">Unpaid</Badge>}</> },
          { key: "dates", header: "Dates", cell: (r) => <span className="num whitespace-nowrap">{fmtDate(r.start_date)}{r.end_date !== r.start_date && ` – ${fmtDate(r.end_date)}`}</span> },
          { key: "days", header: "Days", align: "right", cell: (r) => <span className="num">{r.days}</span> },
          { key: "reason", header: "Reason", cell: (r) => <span className="line-clamp-2 max-w-64 text-sm">{r.reason}</span> },
          { key: "st", header: "Status", cell: (r) => <LeaveStatus l={r} /> },
          { key: "act", header: "", align: "right", cell: (r) => can("employees.approve") && (
            <div className="flex justify-end gap-1">
              {r.status === "pending" && !r.is_mine && <>
                <Button size="sm" variant="soft" onClick={() => setAct({ kind: "approve", l: r })}><Check /> Approve</Button>
                <Button size="sm" variant="ghost" onClick={() => setAct({ kind: "reject", l: r })}><X /> Reject</Button>
              </>}
              {r.status === "pending" && r.is_mine && <span className="text-xs text-muted">Your own request</span>}
              {r.status === "approved" && <Button size="sm" variant="ghost" onClick={() => setAct({ kind: "cancel", l: r })}><Undo2 /> Cancel</Button>}
            </div>) },
        ]} />
      {applyFor && emp && <ApplyLeaveDialog employee={emp} onClose={() => setApplyFor(false)} onDone={refresh} />}
      {act && <DecideDialog act={act} onClose={() => setAct(null)} onDone={refresh} />}
    </div>
  );
}

function DecideDialog({ act, onClose, onDone }: { act: { kind: "approve" | "reject" | "cancel"; l: LeaveT }; onClose: () => void; onDone: () => void }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const { kind, l } = act;
  const needNote = kind === "reject";
  const title = { approve: "Approve leave", reject: "Reject leave", cancel: "Cancel approved leave" }[kind];
  const go = async () => {
    setBusy(true);
    try {
      await api(`/leave/${l.id}/${kind}`, { body: { note: note.trim() || null } });
      toast.success({ approve: "Approved · staff attendance updated", reject: "Request rejected", cancel: "Leave cancelled · attendance restored" }[kind]);
      onDone();
      onClose();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={onClose} title={title} size="sm"
      footer={<><Button variant="outline" onClick={onClose}>Back</Button><Button variant={kind === "approve" ? "default" : "danger"} loading={busy} disabled={needNote && note.trim().length < 3} onClick={go}>{title.split(" ")[0]}</Button></>}>
      <p className="text-sm">
        <b>{l.employee_name}</b> · {l.leave_type} · <span className="num">{fmtDate(l.start_date)}{l.end_date !== l.start_date && ` – ${fmtDate(l.end_date)}`}</span> · {l.days} working day(s)
      </p>
      <p className="mt-1 text-sm text-muted">{l.reason}</p>
      <p className="mt-3 text-xs text-muted">
        {kind === "approve" && (l.is_paid ? "Each working day is marked “Leave” (paid) in staff attendance." : "Each working day is marked “Absent” (unpaid) in staff attendance, so payroll deducts it.")}
        {kind === "cancel" && "Attendance written for this leave is put back as it was. Not possible once that month's payroll is approved."}
      </p>
      <Field label={needNote ? "Reason" : "Note (optional)"} required={needNote} className="mt-3">
        <Textarea value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} />
      </Field>
    </Dialog>
  );
}

function LeaveTypes() {
  const types = useLeaveTypes();
  const qc = useQueryClient();
  const [edit, setEdit] = useState<Partial<LeaveTypeT> | null>(null);
  return (
    <Card><CardContent className="pt-5">
      <div className="mb-3 flex items-center justify-between">
        <p className="text-sm text-muted">Days per session of 0 means no yearly limit. Unpaid leave is deducted in payroll.</p>
        <Button variant="outline" onClick={() => setEdit({ code: "", name: "", name_ur: "", days_per_year: 0, is_paid: true, is_active: true })}><Plus /> Add type</Button>
      </div>
      <DataTable rows={types.data} loading={types.isLoading} rowKey={(r) => r.id}
        columns={[
          { key: "code", header: "Code", cell: (r) => <span className="num">{r.code}</span> },
          { key: "name", header: "Name", cell: (r) => <>{r.name}{r.name_ur && <span className="ml-2 text-muted" dir="rtl">{r.name_ur}</span>}</> },
          { key: "days", header: "Days / session", align: "right", cell: (r) => <span className="num">{r.days_per_year || "No limit"}</span> },
          { key: "paid", header: "Paid", cell: (r) => <Badge tone={r.is_paid ? "success" : "neutral"}>{r.is_paid ? "Paid" : "Unpaid"}</Badge> },
          { key: "act", header: "Active", cell: (r) => r.is_active ? "Yes" : <Badge>Inactive</Badge> },
          { key: "e", header: "", align: "right", cell: (r) => <Button size="icon-sm" variant="ghost" aria-label={`Edit ${r.name}`} onClick={() => setEdit(r)}><Pencil /></Button> },
        ]} />
      {edit && <TypeDialog value={edit} onClose={() => setEdit(null)} onDone={() => qc.invalidateQueries({ queryKey: ["leave-types"] })} />}
    </CardContent></Card>
  );
}

function TypeDialog({ value, onClose, onDone }: { value: Partial<LeaveTypeT>; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ ...value, name_ur: value.name_ur ?? "" });
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      await api(value.id ? `/leave-types/${value.id}` : "/leave-types", { method: value.id ? "PUT" : "POST", body: { ...f, name_ur: f.name_ur || null, days_per_year: Number(f.days_per_year || 0) } });
      toast.success("Saved"); onDone(); onClose();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={onClose} title={value.id ? `Edit ${value.name}` : "Add leave type"} size="sm"
      footer={<Button loading={busy} disabled={!f.code || (f.name ?? "").length < 2} onClick={save}>Save</Button>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Code" required><Input value={f.code} maxLength={10} onChange={(e) => setF({ ...f, code: e.target.value.toUpperCase().replace(/[^A-Z0-9_]/g, "") })} /></Field>
        <Field label="Days per session" hint="0 = no limit"><Input type="number" min={0} max={366} value={f.days_per_year} onChange={(e) => setF({ ...f, days_per_year: Number(e.target.value) })} /></Field>
        <Field label="Name" required><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="Name in Urdu"><Input dir="rtl" value={f.name_ur} onChange={(e) => setF({ ...f, name_ur: e.target.value })} /></Field>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={!!f.is_paid} onChange={(e) => setF({ ...f, is_paid: e.target.checked })} /> Paid leave</label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={!!f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> Active</label>
      </div>
    </Dialog>
  );
}
