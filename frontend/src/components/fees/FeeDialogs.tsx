import { useQuery } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Field, Input, Select } from "@/components/ui/primitives";
import { api, idempotencyKey } from "@/lib/api";
import { METHODS } from "@/lib/finance";
import { errMsg } from "@/lib/hooks";
import { fmtDate, isoToday, money } from "@/lib/utils";

/** Split one voucher into dated installments; the voucher's due date follows the first unpaid one. */
export function InstallmentsDialog({ invoice, editable, onClose, onSaved }: { invoice: { id: number; invoice_no: string }; editable: boolean; onClose: () => void; onSaved: () => void }) {
  const { data } = useQuery({ queryKey: ["installments", invoice.id], queryFn: () => api<any>(`/fees/invoices/${invoice.id}/installments`) });
  const [rows, setRows] = useState<{ due_date: string; amount: string }[]>([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!data) return;
    if (data.installments.length) setRows(data.installments.map((i: any) => ({ due_date: i.due_date, amount: i.amount })));
    else {
      const half = (Number(data.total) / 2).toFixed(2);
      const d = new Date(`${data.due_date}T00:00:00`);
      d.setMonth(d.getMonth() + 1);
      const next = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
      setRows([{ due_date: data.due_date, amount: half }, { due_date: next, amount: (Number(data.total) - Number(half)).toFixed(2) }]);
    }
  }, [data]);
  if (!data) return null;
  const sum = rows.reduce((s, r) => s + Number(r.amount || 0), 0);
  const total = Number(data.total);
  const ordered = rows.every((r, i) => i === 0 || r.due_date > rows[i - 1].due_date);
  const balanced = Math.abs(sum - total) < 0.005;
  const save = async (plan: typeof rows) => {
    setBusy(true);
    try {
      await api(`/fees/invoices/${invoice.id}/installments`, { method: "PUT", body: { installments: plan } });
      toast.success(plan.length ? "Installment plan saved" : "Installment plan removed");
      onSaved(); onClose();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="lg" title={`Installments · ${invoice.invoice_no}`}
      description={`Voucher total ${money(total)}, paid ${money(data.paid_amount)}. The defaulters list counts only installments that are past due.`}
      footer={editable ? <>
        {data.installments.length > 0 && <Button variant="outline" className="me-auto" disabled={busy} onClick={() => save([])}>Remove plan</Button>}
        <Button variant="outline" onClick={onClose}>Cancel</Button>
        <Button loading={busy} disabled={rows.length < 2 || !balanced || !ordered || rows.some((r) => !r.due_date || !(Number(r.amount) > 0))} onClick={() => save(rows)}>Save plan</Button>
      </> : <Button variant="outline" onClick={onClose}>Close</Button>}>
      {editable ? (
        <>
          {rows.map((r, i) => {
            const st = data.installments[i]?.status;
            return (
              <div key={i} className="mb-2 flex items-center gap-2">
                <span className="w-6 text-sm text-muted">{i + 1}.</span>
                <Input type="date" className="w-44" aria-label={`Installment ${i + 1} due date`} value={r.due_date} onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, due_date: e.target.value } : x)))} />
                <Input type="number" min="1" step="0.01" className="w-36" aria-label={`Installment ${i + 1} amount`} value={r.amount} onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, amount: e.target.value } : x)))} />
                {st && <Badge tone={st === "paid" ? "success" : st === "partial" ? "warning" : "neutral"}>{st}</Badge>}
                <Button size="icon" variant="ghost" aria-label="Remove installment" disabled={rows.length <= 2} onClick={() => setRows(rows.filter((_, j) => j !== i))}><Trash2 /></Button>
              </div>
            );
          })}
          {rows.length < 12 && <Button size="sm" variant="outline" onClick={() => setRows([...rows, { due_date: "", amount: "" }])}>Add installment</Button>}
          <p className={`mt-3 text-sm ${balanced ? "text-muted" : "text-danger"}`}>Installments add up to {money(sum)}{!balanced && ` — must equal ${money(total)}`}.</p>
          {!ordered && <p className="text-sm text-danger">Due dates must be in order, each after the previous one.</p>}
        </>
      ) : data.installments.length ? (
        <ul className="divide-y divide-border text-sm">{data.installments.map((i: any) => <li key={i.seq} className="flex justify-between py-1.5"><span>{i.seq}. due {fmtDate(i.due_date)}</span><span className="num">{money(i.amount)} <Badge>{i.status}</Badge></span></li>)}</ul>
      ) : <p className="text-sm text-muted">No installment plan. The whole voucher is due on {fmtDate(data.due_date)}.</p>}
    </Dialog>
  );
}

/** Pay back a student's advance credit (money paid beyond what was billed). */
export function RefundDialog({ student, credit, onClose, onDone }: { student: { id: number; full_name: string }; credit: number; onClose: () => void; onDone: () => void }) {
  const [key] = useState(idempotencyKey);
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState({ amount: credit.toFixed(2), method: "cash", reference: "", refunded_on: isoToday(), reason: "" });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const over = Number(f.amount) > credit + 0.001;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={`Refund advance · ${student.full_name}`}
      description={`Advance credit available ${money(credit)}. The refund is recorded on the student's ledger and paid out of the cashbook.`}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button variant="danger" loading={busy} disabled={!(Number(f.amount) > 0) || over || f.reason.trim().length < 3} onClick={async () => {
        setBusy(true);
        try {
          const r = await api<any>("/fees/refunds", { body: { student_id: student.id, amount: f.amount, method: f.method, reference: f.reference || null, refunded_on: f.refunded_on, reason: f.reason.trim(), idempotency_key: key } });
          toast.success(`${r.refund_no}: ${money(r.amount)} refunded`); onDone(); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Refund</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Amount" required error={over ? "More than the advance credit" : undefined}><Input type="number" min="1" step="0.01" value={f.amount} onChange={set("amount")} /></Field>
        <Field label="Date" required><Input type="date" max={isoToday()} value={f.refunded_on} onChange={set("refunded_on")} /></Field>
        <Field label="Paid by"><Select value={f.method} onChange={set("method")}>{METHODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></Field>
        <Field label="Reference"><Input value={f.reference} onChange={set("reference")} /></Field>
        <Field label="Reason" required className="sm:col-span-2"><Input value={f.reason} onChange={set("reason")} placeholder="e.g. Student left school, advance returned" /></Field>
      </div>
    </Dialog>
  );
}
