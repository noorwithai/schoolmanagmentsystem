import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Field, Input, Select, Textarea } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { errMsg } from "@/lib/hooks";
import { LEAVE_TONE, useLeaveTypes, type BalanceT, type LeaveT } from "@/lib/staff";
import { cn, fmtDate, isoToday } from "@/lib/utils";

/** Apply for leave: for yourself (no employee) or, with permission, on behalf of an employee. */
export function ApplyLeaveDialog({ employee, balances, onClose, onDone }: {
  employee?: { id: number; full_name: string } | null;
  balances?: BalanceT[];
  onClose: () => void;
  onDone: () => void;
}) {
  const types = useLeaveTypes();
  const active = (types.data ?? []).filter((t) => t.is_active);
  const [f, setF] = useState({ leave_type_id: "", start_date: isoToday(), end_date: isoToday(), reason: "" });
  const [busy, setBusy] = useState(false);
  const typeId = f.leave_type_id || String(active[0]?.id ?? "");
  const valid = f.end_date >= f.start_date;
  const days = useQuery({
    queryKey: ["leave-days", f.start_date, f.end_date],
    queryFn: () => api<{ days: number }>(`/leave/working-days?start_date=${f.start_date}&end_date=${f.end_date}`),
    enabled: valid && !!f.start_date && !!f.end_date,
  });
  const bal = balances?.find((b) => String(b.leave_type_id) === typeId);
  const over = bal?.remaining != null && days.data != null && days.data.days > bal.remaining - bal.pending;
  const save = async () => {
    setBusy(true);
    try {
      const r = await api<LeaveT>("/leave", { body: { ...f, leave_type_id: Number(typeId), employee_id: employee?.id ?? null, reason: f.reason.trim() } });
      toast.success(`${r.leave_no} submitted for approval (${r.days} working day${r.days === 1 ? "" : "s"})`);
      onDone();
      onClose();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={onClose} title={employee ? `Leave for ${employee.full_name}` : "Apply for leave"}
      description="Weekly off days and holidays on the school calendar are not counted."
      footer={<Button loading={busy} disabled={!typeId || !valid || f.reason.trim().length < 3 || days.data?.days === 0} onClick={save}>Submit</Button>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Leave type" required className="sm:col-span-2">
          <Select value={typeId} onChange={(e) => setF({ ...f, leave_type_id: e.target.value })}>
            {active.map((t) => <option key={t.id} value={t.id}>{t.name}{t.is_paid ? "" : " (unpaid)"}{t.days_per_year ? ` · ${t.days_per_year} days a session` : ""}</option>)}
          </Select>
        </Field>
        <Field label="From" required><Input type="date" value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value, end_date: e.target.value > f.end_date ? e.target.value : f.end_date })} /></Field>
        <Field label="To" required error={valid ? undefined : "Cannot end before it starts"}><Input type="date" value={f.end_date} min={f.start_date} onChange={(e) => setF({ ...f, end_date: e.target.value })} /></Field>
        <Field label="Reason" required className="sm:col-span-2"><Textarea value={f.reason} maxLength={500} onChange={(e) => setF({ ...f, reason: e.target.value })} /></Field>
      </div>
      <p className={cn("mt-3 text-sm", over ? "text-danger" : "text-muted")} role={over ? "alert" : undefined}>
        {days.data ? <><b className="num">{days.data.days}</b> working day{days.data.days === 1 ? "" : "s"}</> : "…"}
        {bal?.remaining != null && <> · {bal.remaining} left{bal.pending ? `, ${bal.pending} pending` : ""}</>}
        {over && " · this is more than remains"}
        {days.data?.days === 0 && " · choose dates that include a working day"}
      </p>
    </Dialog>
  );
}

export function BalanceCards({ balances }: { balances: BalanceT[] }) {
  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      {balances.map((b) => (
        <div key={b.leave_type_id} className="rounded-xl border border-border bg-surface p-3">
          <div className="flex items-center justify-between gap-2">
            <p className="text-sm font-medium">{b.name}</p>
            {!b.is_paid && <Badge>Unpaid</Badge>}
          </div>
          <p className="mt-1 text-2xl font-semibold num">{b.remaining ?? "—"}{b.entitled != null && <span className="text-sm font-normal text-muted"> / {b.entitled}</span>}</p>
          <p className="text-xs text-muted">{b.entitled == null ? `${b.used} day(s) taken · no yearly limit` : `${b.used} taken${b.pending ? ` · ${b.pending} pending` : ""}`}</p>
        </div>
      ))}
    </div>
  );
}

export function LeaveStatus({ l }: { l: LeaveT }) {
  return (
    <div>
      <Badge tone={LEAVE_TONE[l.status]}>{l.status[0].toUpperCase() + l.status.slice(1)}</Badge>
      {(l.reviewed_by || l.review_note) && (
        <p className="mt-0.5 max-w-56 text-xs text-muted">{l.reviewed_by}{l.reviewed_at && `, ${fmtDate(l.reviewed_at)}`}{l.review_note && ` — ${l.review_note}`}</p>
      )}
    </div>
  );
}
