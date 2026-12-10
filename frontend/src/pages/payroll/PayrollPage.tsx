import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BadgeCheck, CalendarPlus, FileClock, HandCoins, Wallet } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Field, Input, PageHeader, StatCard } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";
import { fmtDate, money } from "@/lib/utils";

export function periodLabel(p: string) {
  return new Date(`${p}-01T00:00:00`).toLocaleString("en", { month: "long", year: "numeric" });
}

function lastMonth() {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

export default function PayrollPage() {
  const { me, can } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const nav = useNavigate();
  const summary = useQuery({ queryKey: ["payroll-summary"], queryFn: () => api<any>("/payroll/summary") });
  const runs = useQuery({ queryKey: ["payroll-runs"], queryFn: () => api<any[]>("/payroll/runs") });
  const [gen, setGen] = useState(false);
  return (
    <>
      <PageHeader title="Payroll" subtitle="Monthly salaries from the salary structure, staff attendance, bonuses, loans and adjustments."
        actions={<>
          <Button variant="outline" asChild><Link to="/payroll/structure">Salary structure</Link></Button>
          <Button variant="outline" asChild><Link to="/payroll/loans">Advances & loans</Link></Button>
          <Button variant="outline" asChild><Link to="/payroll/bonus">Bonus schemes</Link></Button>
          {can("payroll.create") && <Button onClick={() => setGen(true)}><CalendarPlus /> Generate payroll</Button>}
        </>} />
      <div className="mb-4 grid gap-4 sm:grid-cols-3">
        <StatCard loading={summary.isLoading} label="Salaries approved, not paid" value={money(summary.data?.outstanding_salaries, cur)} icon={<Wallet />} tone="warning" />
        <StatCard loading={summary.isLoading} label="Advances & loans to recover" value={money(summary.data?.loans_outstanding, cur)} icon={<HandCoins />} tone="info" />
        <StatCard loading={summary.isLoading} label="Draft payrolls awaiting approval" value={summary.data?.draft_runs ?? 0} icon={<FileClock />} />
      </div>
      <DataTable rows={runs.data} loading={runs.isLoading} rowKey={(r: any) => r.id} onRowClick={(r: any) => nav(`/payroll/runs/${r.id}`)}
        empty="No payroll yet. Generate one for last month to start."
        columns={[
          { key: "p", header: "Month", cell: (r: any) => <span className="font-medium">{periodLabel(r.period)}</span>, sortValue: (r: any) => r.period },
          { key: "s", header: "Status", cell: (r: any) => r.status === "approved"
            ? <Badge tone="success"><BadgeCheck className="size-3" /> Approved</Badge> : <Badge tone="warning">Draft</Badge> },
          { key: "e", header: "Staff", align: "center", cell: (r: any) => r.employees },
          { key: "g", header: "Gross", align: "right", cell: (r: any) => <span className="num">{money(r.totals.gross, "")}</span> },
          { key: "d", header: "Deductions", align: "right", cell: (r: any) => <span className="num">{money(r.totals.deductions, "")}</span> },
          { key: "n", header: "Net payable", align: "right", cell: (r: any) => <b className="num">{money(r.totals.net, "")}</b> },
          { key: "pd", header: "Paid", align: "right", cell: (r: any) => <span className="num">{money(r.totals.paid, "")}</span> },
          { key: "o", header: "Outstanding", align: "right", cell: (r: any) => Number(r.totals.outstanding) > 0 ? <span className="num font-medium text-danger">{money(r.totals.outstanding, "")}</span> : <span className="text-muted">—</span> },
          { key: "by", header: "Prepared / approved", cell: (r: any) => <span className="text-xs text-muted">{r.created_by ?? "—"}{r.approved_by && ` / ${r.approved_by} · ${fmtDate(r.approved_at)}`}</span> },
        ]} />
      {gen && <GenerateDialog onClose={() => setGen(false)} />}
    </>
  );
}

function GenerateDialog({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const [period, setPeriod] = useState(lastMonth());
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title="Generate payroll"
      description="Creates a draft payslip for every employee who worked in the month. Nothing is paid or posted until the payroll is approved."
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!/^\d{4}-\d{2}$/.test(period)} onClick={async () => {
        setBusy(true);
        try {
          const r = await api<any>("/payroll/runs", { body: { period, notes: notes || null } });
          toast.success(`${r.employees} payslips prepared`);
          qc.invalidateQueries({ queryKey: ["payroll-runs"] }); qc.invalidateQueries({ queryKey: ["payroll-summary"] });
          nav(`/payroll/runs/${r.id}`);
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Generate</Button></>}>
      <div className="grid gap-3">
        <Field label="Month" hint="Mark staff attendance for the month first; absences and late arrivals are deducted from it."><Input type="month" value={period} onChange={(e) => setPeriod(e.target.value)} /></Field>
        <Field label="Notes"><Input value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
      </div>
    </Dialog>
  );
}
