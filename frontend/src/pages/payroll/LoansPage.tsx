import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, HandCoins } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Badge, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { api, idempotencyKey } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";
import { fmtDate, isoToday, money, titleCase } from "@/lib/utils";

const TONE: Record<string, any> = { active: "warning", closed: "success", cancelled: "neutral" };

export default function LoansPage() {
  const { me, can } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const qc = useQueryClient();
  const [status, setStatus] = useState("active");
  const { data, isLoading } = useQuery({ queryKey: ["payroll-loans", status], queryFn: () => api<any[]>(`/payroll/loans${status ? `?status=${status}` : ""}`) });
  const [issue, setIssue] = useState(false);
  const [cancel, setCancel] = useState<any>(null);
  const refresh = () => { for (const k of ["payroll-loans", "payroll-summary", "fin-summary", "fin-accounts", "cashbook"]) qc.invalidateQueries({ queryKey: [k] }); };
  return (
    <>
      <PageHeader title="Advances & loans" subtitle="Money given to staff now and recovered from salary when payroll is approved: an advance in full next month, a loan in fixed installments."
        actions={can("payroll.create") && <Button onClick={() => setIssue(true)}><HandCoins /> Give advance or loan</Button>} />
      <div className="mb-4 flex items-end gap-2">
        <Field label="Status"><Select className="w-40" value={status} onChange={(e) => setStatus(e.target.value)}><option value="active">Being recovered</option><option value="closed">Fully recovered</option><option value="cancelled">Cancelled</option><option value="">All</option></Select></Field>
        {data && status === "active" && <p className="ms-auto text-sm text-muted">Still to recover: <b className="num text-text">{money(data.reduce((s, l) => s + Number(l.outstanding), 0), cur)}</b></p>}
      </div>
      <DataTable rows={data} loading={isLoading} rowKey={(r: any) => r.id} pageSize={50} empty="No advances or loans"
        columns={[
          { key: "no", header: "No.", cell: (r: any) => <span className="num text-xs">{r.loan_no}</span> },
          { key: "e", header: "Employee", cell: (r: any) => <div><p className="font-medium">{r.employee_name}</p>{r.reason && <p className="text-xs text-muted">{r.reason}</p>}</div>, sortValue: (r: any) => r.employee_name },
          { key: "k", header: "Type", cell: (r: any) => titleCase(r.kind) },
          { key: "d", header: "Given on", cell: (r: any) => <span className="num">{fmtDate(r.issued_on)}</span>, sortValue: (r: any) => r.issued_on },
          { key: "a", header: "Amount", align: "right", cell: (r: any) => <span className="num">{money(r.amount, "")}</span> },
          { key: "i", header: "Per month", align: "right", cell: (r: any) => <span className="num">{money(r.installment_amount, "")}</span> },
          { key: "r", header: "Recovered", align: "right", cell: (r: any) => <span className="num">{money(r.recovered_amount, "")}</span> },
          { key: "o", header: "Outstanding", align: "right", cell: (r: any) => <b className="num">{money(r.outstanding, "")}</b>, sortValue: (r: any) => Number(r.outstanding) },
          { key: "s", header: "Status", cell: (r: any) => <Badge tone={TONE[r.status]}>{r.status}</Badge> },
          { key: "x", header: "", align: "right", cell: (r: any) => can("payroll.approve") && r.status === "active" && Number(r.recovered_amount) === 0
            ? <Button size="icon-sm" variant="ghost" aria-label="Cancel" onClick={() => setCancel(r)}><Ban className="text-danger" /></Button> : null },
        ]} />
      {issue && <IssueDialog onClose={() => setIssue(false)} onDone={refresh} />}
      <ConfirmDialog open={!!cancel} onOpenChange={(o) => !o && setCancel(null)} danger requireReason title={`Cancel ${cancel?.loan_no}?`} confirmLabel="Cancel"
        message="For money given in error or returned in cash. Only possible before any recovery. The payment out of the cashbook is reversed."
        onConfirm={async (reason) => {
          try { await api(`/payroll/loans/${cancel.id}/cancel`, { body: { reason } }); toast.success("Cancelled"); refresh(); }
          catch (e) { toast.error(errMsg(e)); throw e; }
        }} />
    </>
  );
}

function IssueDialog({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const staff = useQuery({ queryKey: ["salary-structures"], queryFn: () => api<any[]>("/payroll/structures") });
  const accounts = useQuery({ queryKey: ["payroll-accounts"], queryFn: () => api<any[]>("/payroll/accounts") });
  const [key] = useState(idempotencyKey);
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState({ employee_id: "", kind: "advance", amount: "", installment_amount: "", issued_on: isoToday(), account_id: "", reason: "" });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const months = f.kind === "loan" && Number(f.installment_amount) > 0 ? Math.ceil(Number(f.amount) / Number(f.installment_amount)) : null;
  const ok = f.employee_id && f.account_id && Number(f.amount) > 0 && (f.kind === "advance" || (Number(f.installment_amount) > 0 && Number(f.installment_amount) <= Number(f.amount)));
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title="Give advance or loan"
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!ok} onClick={async () => {
        setBusy(true);
        try {
          const r = await api<any>("/payroll/loans", { body: { employee_id: Number(f.employee_id), kind: f.kind, amount: f.amount, installment_amount: f.kind === "loan" ? f.installment_amount : null, issued_on: f.issued_on, account_id: Number(f.account_id), reason: f.reason || null, idempotency_key: key } });
          toast.success(`${r.loan_no} recorded`); onDone(); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Employee" required className="sm:col-span-2"><Select value={f.employee_id} onChange={set("employee_id")}><option value="">Select…</option>{staff.data?.filter((e) => e.status === "active").map((e) => <option key={e.employee_id} value={e.employee_id}>{e.full_name} · {e.designation} (basic {money(e.basic_salary, "")})</option>)}</Select></Field>
        <Field label="Type"><Select value={f.kind} onChange={set("kind")}><option value="advance">Salary advance (recover in full)</option><option value="loan">Loan (installments)</option></Select></Field>
        <Field label="Amount" required><Input type="number" min="1" value={f.amount} onChange={set("amount")} /></Field>
        {f.kind === "loan" && <Field label="Installment per month" required hint={months ? `About ${months} month(s)` : undefined}><Input type="number" min="1" value={f.installment_amount} onChange={set("installment_amount")} /></Field>}
        <Field label="Date given" required><Input type="date" max={isoToday()} value={f.issued_on} onChange={set("issued_on")} /></Field>
        <Field label="Paid from" required><Select value={f.account_id} onChange={set("account_id")}><option value="">Select…</option>{accounts.data?.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></Field>
        <Field label="Reason" className="sm:col-span-2"><Input value={f.reason} onChange={set("reason")} /></Field>
      </div>
    </Dialog>
  );
}
