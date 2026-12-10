import { useQuery, useQueryClient } from "@tanstack/react-query";
import { History, Pencil, Save, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, CardHeader, CardTitle, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";
import { fmtDate, money, titleCase } from "@/lib/utils";
import { periodLabel } from "./PayrollPage";

export default function SalaryStructurePage() {
  const { me, can } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const [show, setShow] = useState("active");
  const { data, isLoading } = useQuery({ queryKey: ["salary-structures"], queryFn: () => api<any[]>("/payroll/structures") });
  const [edit, setEdit] = useState<any>(null);
  const [hist, setHist] = useState<any>(null);
  const rows = data?.filter((e) => show === "all" || e.status === "active");
  return (
    <>
      <PageHeader title="Salary structure" subtitle="Basic salary, recurring allowances and deductions for each employee. Changes apply to payrolls generated or recalculated afterwards." />
      <PayrollSettings />
      <div className="mb-3 flex items-end gap-2">
        <Field label="Show"><Select className="w-40" value={show} onChange={(e) => setShow(e.target.value)}><option value="active">Active staff</option><option value="all">Everyone</option></Select></Field>
        {rows && <p className="ms-auto text-sm text-muted">Monthly gross: <b className="num text-text">{money(rows.reduce((s, e) => s + Number(e.monthly_gross), 0), cur)}</b></p>}
      </div>
      <DataTable rows={rows} loading={isLoading} rowKey={(r: any) => r.employee_id} pageSize={100}
        columns={[
          { key: "n", header: "Employee", cell: (r: any) => <div><p className="font-medium">{r.full_name} {r.status !== "active" && <Badge>{r.status}</Badge>}</p><p className="text-xs text-muted">{r.employee_no} · {r.designation} · {titleCase(r.employee_type)}</p></div>, sortValue: (r: any) => r.full_name },
          { key: "b", header: "Basic", align: "right", cell: (r: any) => <span className="num">{money(r.basic_salary, "")}</span>, sortValue: (r: any) => Number(r.basic_salary) },
          { key: "c", header: "Allowances & deductions", cell: (r: any) => <span className="text-xs text-muted">{r.components.filter((c: any) => c.is_active).map((c: any) => `${c.kind === "deduction" ? "−" : "+"}${c.name} ${money(c.amount, "")}`).join(" · ") || "—"}</span> },
          { key: "g", header: "Monthly gross", align: "right", cell: (r: any) => <span className="num">{money(r.monthly_gross, "")}</span> },
          { key: "net", header: "Net before attendance", align: "right", cell: (r: any) => <b className="num">{money(r.monthly_net_before_attendance, "")}</b> },
          { key: "a", header: "", align: "right", cell: (r: any) => (
            <div className="flex justify-end gap-1">
              <Button size="icon-sm" variant="ghost" aria-label={`Salary history of ${r.full_name}`} onClick={() => setHist(r)}><History /></Button>
              {can("payroll.edit") && <Button size="icon-sm" variant="ghost" aria-label={`Edit salary of ${r.full_name}`} onClick={() => setEdit(r)}><Pencil /></Button>}
            </div>) },
        ]} />
      {edit && <StructureDialog emp={edit} onClose={() => setEdit(null)} />}
      {hist && <HistoryDialog emp={hist} cur={cur} onClose={() => setHist(null)} />}
    </>
  );
}

function PayrollSettings() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["payroll-settings"], queryFn: () => api<any>("/payroll/settings") });
  const [f, setF] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (data) setF(data); }, [data]);
  if (!f) return null;
  const editable = can("payroll.approve");
  return (
    <Card className="mb-4">
      <CardHeader><CardTitle>Payroll policy</CardTitle></CardHeader>
      <CardContent className="flex flex-wrap items-end gap-3">
        <Field label="Per-day salary divides basic by" hint="0 = the number of days in that month"><Input type="number" min="0" max="31" className="w-28" disabled={!editable} value={f.payroll_days_basis} onChange={(e) => setF({ ...f, payroll_days_basis: e.target.value })} /></Field>
        <Field label="Late arrivals that make one day's deduction" hint="0 = lates are not deducted"><Input type="number" min="0" max="31" className="w-28" disabled={!editable} value={f.late_marks_per_deduction} onChange={(e) => setF({ ...f, late_marks_per_deduction: e.target.value })} /></Field>
        <Field label="Overtime rate per hour"><Input type="number" min="0" className="w-32" disabled={!editable} value={f.overtime_rate_per_hour} onChange={(e) => setF({ ...f, overtime_rate_per_hour: e.target.value })} /></Field>
        {editable && <Button variant="outline" loading={busy} onClick={async () => {
          setBusy(true);
          try { await api("/payroll/settings", { method: "PUT", body: { payroll_days_basis: Number(f.payroll_days_basis), late_marks_per_deduction: Number(f.late_marks_per_deduction), overtime_rate_per_hour: Number(f.overtime_rate_per_hour) } }); toast.success("Payroll policy saved"); qc.invalidateQueries({ queryKey: ["payroll-settings"] }); }
          catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
        }}><Save /> Save policy</Button>}
        <p className="basis-full text-xs text-muted">Absent days and half days are deducted at the per-day rate. Approved leave is paid. Staff who join or leave mid-month are paid for the days employed.</p>
      </CardContent>
    </Card>
  );
}

function StructureDialog({ emp, onClose }: { emp: any; onClose: () => void }) {
  const qc = useQueryClient();
  const [basic, setBasic] = useState(emp.basic_salary);
  const [comps, setComps] = useState<any[]>(emp.components.map((c: any) => ({ name: c.name, kind: c.kind, amount: c.amount, is_active: c.is_active })));
  const [busy, setBusy] = useState(false);
  const upd = (i: number, patch: any) => setComps(comps.map((c, j) => (j === i ? { ...c, ...patch } : c)));
  const valid = Number(basic) >= 0 && comps.every((c) => c.name.trim().length >= 2 && Number(c.amount) >= 0);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="lg" title={`Salary of ${emp.full_name}`} description={`${emp.designation} · ${emp.employee_no}`}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!valid} onClick={async () => {
        setBusy(true);
        try {
          await api(`/payroll/structures/${emp.employee_id}`, { method: "PUT", body: { basic_salary: basic, components: comps.map((c) => ({ ...c, name: c.name.trim() })) } });
          toast.success("Salary structure saved"); qc.invalidateQueries({ queryKey: ["salary-structures"] }); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button></>}>
      <Field label="Basic salary (monthly)" required><Input type="number" min="0" className="w-48" value={basic} onChange={(e) => setBasic(e.target.value)} /></Field>
      <p className="mb-1.5 mt-4 text-sm font-medium">Recurring allowances and deductions</p>
      {comps.map((c, i) => (
        <div key={i} className="mb-2 flex items-center gap-2">
          <Select className="w-32" value={c.kind} onChange={(e) => upd(i, { kind: e.target.value })}><option value="allowance">Allowance</option><option value="deduction">Deduction</option></Select>
          <Input className="flex-1" placeholder="e.g. House rent, Conveyance, EOBI" value={c.name} onChange={(e) => upd(i, { name: e.target.value })} />
          <Input className="w-28" type="number" min="0" value={c.amount} onChange={(e) => upd(i, { amount: e.target.value })} />
          <label className="flex items-center gap-1 text-xs"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={c.is_active} onChange={(e) => upd(i, { is_active: e.target.checked })} /> On</label>
          <Button size="icon" variant="ghost" aria-label="Remove" onClick={() => setComps(comps.filter((_, j) => j !== i))}><Trash2 /></Button>
        </div>
      ))}
      <Button size="sm" variant="outline" onClick={() => setComps([...comps, { name: "", kind: "allowance", amount: "0", is_active: true }])}>Add line</Button>
    </Dialog>
  );
}

function HistoryDialog({ emp, cur, onClose }: { emp: any; cur: string; onClose: () => void }) {
  const { data } = useQuery({ queryKey: ["payroll-history", emp.employee_id], queryFn: () => api<any>(`/payroll/employees/${emp.employee_id}/history`) });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="lg" title={`Salary history · ${emp.full_name}`}>
      {!data ? <p className="text-sm text-muted">Loading…</p> : (
        <div className="space-y-4 text-sm">
          <div>
            <p className="mb-1 font-medium">Payslips</p>
            <ul className="divide-y divide-border">
              {data.payslips.map((s: any) => <li key={s.id} className="flex justify-between gap-2 py-1.5"><span>{periodLabel(s.period)} <span className="text-xs text-muted">{s.slip_no}{s.run_status === "draft" && " · draft"}</span></span><span className="num">{money(s.net_amount, cur)} {Number(s.outstanding) > 0 && s.run_status === "approved" && <span className="text-danger">({money(s.outstanding, "")} due)</span>}</span></li>)}
              {data.payslips.length === 0 && <li className="py-2 text-muted">No payslips yet.</li>}
            </ul>
          </div>
          <div>
            <p className="mb-1 font-medium">Payments</p>
            <ul className="divide-y divide-border">
              {data.payments.map((p: any) => <li key={p.id} className="flex justify-between gap-2 py-1.5"><span>{fmtDate(p.paid_on)} · {titleCase(p.method)} {p.period && <span className="text-xs text-muted">for {periodLabel(p.period)}</span>}</span><span className={`num ${p.status === "reversed" ? "text-muted line-through" : ""}`}>{money(p.amount, cur)}</span></li>)}
              {data.payments.length === 0 && <li className="py-2 text-muted">No payments yet.</li>}
            </ul>
          </div>
          <div>
            <p className="mb-1 font-medium">Advances & loans</p>
            <ul className="divide-y divide-border">
              {data.loans.map((l: any) => <li key={l.id} className="flex justify-between gap-2 py-1.5"><span>{l.loan_no} · {titleCase(l.kind)} · {fmtDate(l.issued_on)} <Badge>{l.status}</Badge></span><span className="num">{money(l.amount, cur)} · {money(l.outstanding, "")} left</span></li>)}
              {data.loans.length === 0 && <li className="py-2 text-muted">None.</li>}
            </ul>
          </div>
        </div>
      )}
    </Dialog>
  );
}
