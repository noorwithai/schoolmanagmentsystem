import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BadgeCheck, Download, HandCoins, Pencil, Printer, RefreshCw, RotateCcw, Trash2, Undo2 } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Badge, Card, Field, Input, PageHeader, Select, Skeleton } from "@/components/ui/primitives";
import { api, idempotencyKey, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { METHODS } from "@/lib/finance";
import { errMsg } from "@/lib/hooks";
import { fmtDate, isoToday, money, titleCase } from "@/lib/utils";
import { periodLabel } from "./PayrollPage";

const SLIP_TONE: Record<string, any> = { unpaid: "danger", partial: "warning", paid: "success" };

export default function PayrollRunPage() {
  const { id } = useParams();
  const { me, can } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const qc = useQueryClient();
  const nav = useNavigate();
  const { data: run, isLoading } = useQuery({ queryKey: ["payroll-run", id], queryFn: () => api<any>(`/payroll/runs/${id}`) });
  const payments = useQuery({ queryKey: ["payroll-payments", id], queryFn: () => api<any[]>(`/payroll/payments?run_id=${id}`) });
  const [adjust, setAdjust] = useState<any>(null);
  const [pay, setPay] = useState<any>(null);
  const [payAll, setPayAll] = useState(false);
  const [confirm, setConfirm] = useState<null | "approve" | "reopen" | "discard" | "recalc">(null);
  const [reverse, setReverse] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const refresh = () => {
    for (const k of ["payroll-run", "payroll-payments", "payroll-runs", "payroll-summary", "fin-summary", "fin-accounts", "cashbook", "dashboard"]) qc.invalidateQueries({ queryKey: [k] });
  };
  if (isLoading || !run) return <Skeleton className="h-64" />;
  const draft = run.status === "draft";
  const t = run.totals;
  const selfApproval = run.created_by_id === me?.id;
  const slipName = Object.fromEntries(run.payslips.map((s: any) => [s.id, s.employee_name]));

  const act = async (kind: "approve" | "recalc" | "reopen" | "discard", reason?: string) => {
    setBusy(true);
    try {
      if (kind === "discard") { await api(`/payroll/runs/${id}`, { method: "DELETE" }); toast.success("Draft discarded"); refresh(); nav("/payroll"); return; }
      const path = { approve: "approve", recalc: "recalculate", reopen: "reopen" }[kind];
      await api(`/payroll/runs/${id}/${path}`, { body: kind === "reopen" ? { reason } : {} });
      toast.success({ approve: "Payroll approved", recalc: "Recalculated from current attendance and structure", reopen: "Payroll reopened for changes" }[kind]);
      refresh();
    } catch (e) { toast.error(errMsg(e)); throw e; } finally { setBusy(false); }
  };

  return (
    <>
      <PageHeader title={`Payroll · ${periodLabel(run.period)}`}
        subtitle={`${run.employees} payslips · prepared by ${run.created_by ?? "—"}${run.approved_by ? ` · approved by ${run.approved_by} on ${fmtDate(run.approved_at)}` : ""}`}
        actions={<>
          {can("payroll.export") && <Button variant="outline" onClick={() => openFile(`/payroll/runs/${id}/export`, { download: `payroll_${run.period}.xlsx` }).catch((e) => toast.error(errMsg(e)))}><Download /> Excel</Button>}
          {draft && can("payroll.edit") && <Button variant="outline" onClick={() => setConfirm("recalc")}><RefreshCw /> Recalculate</Button>}
          {draft && can("payroll.edit") && <Button variant="outline" onClick={() => setConfirm("discard")}><Trash2 /> Discard</Button>}
          {draft && can("payroll.approve") && <Button disabled={selfApproval} title={selfApproval ? "Another person must approve the payroll you prepared" : undefined} onClick={() => setConfirm("approve")}><BadgeCheck /> Approve</Button>}
          {!draft && can("payroll.approve") && <Button variant="outline" onClick={() => setConfirm("reopen")}><Undo2 /> Reopen</Button>}
          {!draft && can("payroll.create") && Number(t.outstanding) > 0 && <Button onClick={() => setPayAll(true)}><HandCoins /> Pay all outstanding</Button>}
        </>} />
      {draft && <div className="mb-4 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-sm">
        Draft: review each payslip, add overtime or one-off adjustments, then a different person with approval rights approves it. Loans are recovered and salaries can be paid only after approval.
        {selfApproval && can("payroll.approve") && <span className="text-muted"> You prepared this payroll, so someone else must approve it.</span>}
      </div>}
      <div className="mb-4 grid gap-3 sm:grid-cols-5">
        {[["Gross", t.gross], ["Deductions", t.deductions], ["Net payable", t.net], ["Paid", t.paid], ["Outstanding", t.outstanding]].map(([l, v]) => (
          <Card key={l} className="p-3"><p className="text-xs text-muted">{l}</p><p className="num mt-0.5 text-lg font-semibold">{money(v, cur)}</p></Card>
        ))}
      </div>
      <DataTable rows={run.payslips} rowKey={(r: any) => r.id} pageSize={100} empty="No employees in this payroll"
        columns={[
          { key: "e", header: "Employee", cell: (r: any) => <div><p className="font-medium">{r.employee_name}</p><p className="text-xs text-muted">{r.slip_no} · {r.designation}</p></div>, sortValue: (r: any) => r.employee_name },
          { key: "att", header: "Attendance", cell: (r: any) => (
            <p className="text-xs text-muted">
              <span className="num">{r.present_days}</span> present{r.absent_days > 0 && <> · <span className="text-danger">{r.absent_days} absent</span></>}{r.late_days > 0 && ` · ${r.late_days} late`}{r.half_days > 0 && ` · ${r.half_days} half`}{r.leave_days > 0 && ` · ${r.leave_days} leave`}
              {r.unmarked_days > 0 && <span className="block text-amber-600">{r.unmarked_days} day(s) not marked</span>}
              {r.employed_days < r.days_in_period && <span className="block">Employed {r.employed_days}/{r.days_in_period} days</span>}
            </p>) },
          { key: "g", header: "Gross", align: "right", cell: (r: any) => <span className="num">{money(r.gross_amount, "")}</span>, sortValue: (r: any) => Number(r.gross_amount) },
          { key: "d", header: "Deductions", align: "right", cell: (r: any) => <span className="num">{money(r.deduction_amount, "")}</span> },
          { key: "n", header: "Net", align: "right", cell: (r: any) => <b className="num">{money(r.net_amount, "")}</b>, sortValue: (r: any) => Number(r.net_amount) },
          { key: "p", header: "Paid", align: "right", cell: (r: any) => draft ? <span className="text-muted">—</span> : <div className="flex flex-col items-end"><span className="num">{money(r.paid_amount, "")}</span><Badge tone={SLIP_TONE[r.status]}>{r.status}</Badge></div> },
          { key: "a", header: "", align: "right", cell: (r: any) => (
            <div className="flex justify-end gap-1">
              <Button size="icon-sm" variant="ghost" aria-label="Payslip details" onClick={() => setAdjust(r)}><Pencil /></Button>
              {can("payroll.print") && <Button size="icon-sm" variant="ghost" aria-label="Print payslip" onClick={() => openFile(`/payroll/payslips/${r.id}/pdf`)}><Printer /></Button>}
              {!draft && can("payroll.create") && Number(r.outstanding) > 0 && <Button size="sm" variant="soft" onClick={() => setPay(r)}><HandCoins /> Pay</Button>}
            </div>) },
        ]} />
      {!draft && (payments.data?.length ?? 0) > 0 && (
        <Card className="mt-4 p-4">
          <p className="mb-2 font-medium">Salary payments</p>
          <ul className="divide-y divide-border text-sm">
            {payments.data!.map((p) => (
              <li key={p.id} className="flex items-center gap-3 py-2">
                <div className="flex-1"><p>{slipName[p.payslip_id] ?? "—"} · <b className="num">{money(p.amount, cur)}</b></p>
                  <p className="text-xs text-muted">{fmtDate(p.paid_on)} · {titleCase(p.method)}{p.reference && ` · ${p.reference}`}</p>
                  {p.status === "reversed" && <p className="text-xs text-danger">Reversed: {p.reversal_reason}</p>}</div>
                <Badge tone={p.status === "posted" ? "success" : "danger"}>{p.status}</Badge>
                {p.status === "posted" && can("payroll.approve") && <Button size="icon-sm" variant="ghost" aria-label="Reverse payment" onClick={() => setReverse(p)}><RotateCcw className="text-danger" /></Button>}
              </li>
            ))}
          </ul>
        </Card>
      )}
      {adjust && <SlipDialog slip={adjust} editable={draft && can("payroll.edit")} cur={cur} onClose={() => setAdjust(null)} onSaved={refresh} />}
      {pay && <PayDialog slip={pay} onClose={() => setPay(null)} onDone={refresh} />}
      {payAll && <PayAllDialog run={run} onClose={() => setPayAll(false)} onDone={refresh} />}
      <ConfirmDialog open={confirm === "approve"} onOpenChange={(o) => !o && setConfirm(null)} title={`Approve payroll for ${periodLabel(run.period)}?`} confirmLabel="Approve"
        message={<>Net payable {money(t.net, cur)} for {run.employees} staff. Payslips are frozen, advance and loan installments are recovered, and salaries can then be paid.</>}
        onConfirm={() => act("approve")} />
      <ConfirmDialog open={confirm === "recalc"} onOpenChange={(o) => !o && setConfirm(null)} title="Recalculate all payslips?" confirmLabel="Recalculate"
        message="Attendance, salary structure, bonuses and loans are read again. Overtime hours and manual adjustments you entered are kept."
        onConfirm={() => act("recalc")} />
      <ConfirmDialog open={confirm === "discard"} onOpenChange={(o) => !o && setConfirm(null)} danger title="Discard this draft payroll?" confirmLabel="Discard"
        message="The draft payslips are removed. Nothing has been paid or posted from a draft. You can generate the month again."
        onConfirm={() => act("discard")} />
      <ConfirmDialog open={confirm === "reopen"} onOpenChange={(o) => !o && setConfirm(null)} danger requireReason title="Reopen this payroll?" confirmLabel="Reopen"
        message="Only possible while no salary has been paid (reverse payments first). Loan recoveries are undone and the payroll returns to draft for correction and re-approval."
        onConfirm={(reason) => act("reopen", reason)} />
      <ConfirmDialog open={!!reverse} onOpenChange={(o) => !o && setReverse(null)} danger requireReason title="Reverse this salary payment?" confirmLabel="Reverse payment"
        message="The payment stays on record as reversed, the cashbook gets a mirror entry and the payslip shows the amount as outstanding again."
        onConfirm={async (reason) => {
          try { await api(`/payroll/payments/${reverse.id}/reverse`, { body: { reason } }); toast.success("Payment reversed"); refresh(); }
          catch (e) { toast.error(errMsg(e)); throw e; }
        }} />
      {busy && <span className="sr-only" aria-live="polite">Working…</span>}
    </>
  );
}

function SlipDialog({ slip, editable, cur, onClose, onSaved }: { slip: any; editable: boolean; cur: string; onClose: () => void; onSaved: () => void }) {
  const [ot, setOt] = useState(slip.overtime_hours ?? "0");
  const [remarks, setRemarks] = useState(slip.remarks ?? "");
  const [manual, setManual] = useState<{ kind: string; description: string; amount: string }[]>(
    slip.lines.filter((l: any) => l.is_manual).map((l: any) => ({ kind: l.kind, description: l.description, amount: l.amount })));
  const [busy, setBusy] = useState(false);
  const auto = slip.lines.filter((l: any) => !l.is_manual);
  const valid = manual.every((m) => m.description.trim().length >= 2 && Number(m.amount) > 0) && Number(ot) >= 0;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="lg" title={`${slip.employee_name} · ${slip.slip_no}`}
      description={`Basic ${money(slip.basic_salary, cur)} · net ${money(slip.net_amount, cur)}`}
      footer={editable ? <><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!valid} onClick={async () => {
        setBusy(true);
        try {
          await api(`/payroll/payslips/${slip.id}`, { method: "PUT", body: { overtime_hours: ot || "0", remarks: remarks || null, manual_lines: manual.map((m) => ({ ...m, description: m.description.trim() })) } });
          toast.success("Payslip updated"); onSaved(); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save & recalculate</Button></> : <Button variant="outline" onClick={onClose}>Close</Button>}>
      <table className="mb-4 w-full text-sm">
        <tbody className="divide-y divide-border">
          {auto.map((l: any, i: number) => (
            <tr key={i}><td className="py-1.5">{l.description}</td><td className={`num text-end ${l.kind === "deduction" ? "text-danger" : ""}`}>{l.kind === "deduction" ? "−" : ""}{money(l.amount, "")}</td></tr>
          ))}
          {!editable && slip.lines.filter((l: any) => l.is_manual).map((l: any, i: number) => (
            <tr key={`m${i}`}><td className="py-1.5">{l.description} <Badge>adjustment</Badge></td><td className={`num text-end ${l.kind === "deduction" ? "text-danger" : ""}`}>{l.kind === "deduction" ? "−" : ""}{money(l.amount, "")}</td></tr>
          ))}
        </tbody>
      </table>
      {editable ? (
        <div className="space-y-3">
          <Field label="Overtime hours" hint="Paid at the overtime rate set in payroll settings"><Input type="number" min="0" step="0.5" className="w-32" value={ot} onChange={(e) => setOt(e.target.value)} /></Field>
          <div>
            <p className="mb-1.5 text-sm font-medium">One-off adjustments</p>
            {manual.map((m, i) => (
              <div key={i} className="mb-2 flex gap-2">
                <Select className="w-32" value={m.kind} onChange={(e) => setManual(manual.map((x, j) => j === i ? { ...x, kind: e.target.value } : x))}><option value="earning">Earning</option><option value="deduction">Deduction</option></Select>
                <Input className="flex-1" placeholder="Description, e.g. Exam duty allowance" value={m.description} onChange={(e) => setManual(manual.map((x, j) => j === i ? { ...x, description: e.target.value } : x))} />
                <Input className="w-32" type="number" min="1" placeholder="Amount" value={m.amount} onChange={(e) => setManual(manual.map((x, j) => j === i ? { ...x, amount: e.target.value } : x))} />
                <Button size="icon" variant="ghost" aria-label="Remove adjustment" onClick={() => setManual(manual.filter((_, j) => j !== i))}><Trash2 /></Button>
              </div>
            ))}
            <Button size="sm" variant="outline" onClick={() => setManual([...manual, { kind: "earning", description: "", amount: "" }])}>Add adjustment</Button>
          </div>
          <Field label="Remarks"><Input value={remarks} onChange={(e) => setRemarks(e.target.value)} /></Field>
        </div>
      ) : slip.remarks && <p className="text-sm text-muted">Remarks: {slip.remarks}</p>}
    </Dialog>
  );
}

function usePayAccounts() {
  return useQuery({ queryKey: ["payroll-accounts"], queryFn: () => api<{ id: number; name: string; account_type: string }[]>("/payroll/accounts"), staleTime: 60_000 });
}

function PayDialog({ slip, onClose, onDone }: { slip: any; onClose: () => void; onDone: () => void }) {
  const accounts = usePayAccounts();
  const [key] = useState(idempotencyKey);
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState({ amount: slip.outstanding, method: "cash", account_id: "", paid_on: isoToday(), reference: "" });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const over = Number(f.amount) > Number(slip.outstanding);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={`Pay ${slip.employee_name}`} description={`Outstanding ${money(slip.outstanding)}. Part payments are allowed.`}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!Number(f.amount) || over} onClick={async () => {
        setBusy(true);
        try {
          await api("/payroll/payments", { body: { payslip_id: slip.id, amount: f.amount, method: f.method, account_id: f.account_id ? Number(f.account_id) : null, paid_on: f.paid_on, reference: f.reference || null, idempotency_key: key } });
          toast.success("Salary payment recorded"); onDone(); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Record payment</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Amount" required error={over ? "More than the outstanding salary" : undefined}><Input type="number" min="1" step="0.01" value={f.amount} onChange={set("amount")} /></Field>
        <Field label="Date" required><Input type="date" max={isoToday()} value={f.paid_on} onChange={set("paid_on")} /></Field>
        <Field label="Method"><Select value={f.method} onChange={set("method")}>{METHODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></Field>
        <Field label="Paid from" hint="Leave on automatic to use the account set for this method"><Select value={f.account_id} onChange={set("account_id")}><option value="">Automatic</option>{accounts.data?.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></Field>
        <Field label="Reference / cheque no." className="sm:col-span-2"><Input value={f.reference} onChange={set("reference")} /></Field>
      </div>
    </Dialog>
  );
}

function PayAllDialog({ run, onClose, onDone }: { run: any; onClose: () => void; onDone: () => void }) {
  const accounts = usePayAccounts();
  const [key] = useState(() => idempotencyKey().slice(0, 32));
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState({ method: "bank", account_id: "", paid_on: isoToday() });
  const pending = run.payslips.filter((s: any) => Number(s.outstanding) > 0);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title="Pay all outstanding salaries"
      description={`${pending.length} payslip(s), ${money(run.totals.outstanding)} in total, each paid in full in one step.`}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} onClick={async () => {
        setBusy(true);
        try {
          const r = await api<any>("/payroll/payments/bulk", { body: { run_id: run.id, method: f.method, account_id: f.account_id ? Number(f.account_id) : null, paid_on: f.paid_on, idempotency_key: key } });
          toast.success(`${r.paid} salaries paid · ${money(r.total)}`); onDone(); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Pay {money(run.totals.outstanding)}</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Method"><Select value={f.method} onChange={(e) => setF({ ...f, method: e.target.value })}>{METHODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></Field>
        <Field label="Paid from"><Select value={f.account_id} onChange={(e) => setF({ ...f, account_id: e.target.value })}><option value="">Automatic</option>{accounts.data?.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></Field>
        <Field label="Date"><Input type="date" max={isoToday()} value={f.paid_on} onChange={(e) => setF({ ...f, paid_on: e.target.value })} /></Field>
      </div>
    </Dialog>
  );
}
