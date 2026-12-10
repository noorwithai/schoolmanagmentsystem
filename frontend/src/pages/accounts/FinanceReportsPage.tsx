import * as Tabs from "@radix-ui/react-tabs";
import { useQuery } from "@tanstack/react-query";
import { Download, FileText, Printer } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle, Field, Input, PageHeader, Skeleton } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { monthStart } from "@/lib/finance";
import { errMsg } from "@/lib/hooks";
import { currentPeriod, fmtDate, isoToday, money } from "@/lib/utils";

const tabCls = "border-b-2 border-transparent px-3 py-2 text-sm text-muted data-[state=active]:border-primary data-[state=active]:font-medium data-[state=active]:text-primary";
const axis = { fontSize: 11, fill: "var(--muted)" };
const download = (path: string, name: string) => openFile(path, { download: name }).catch((e) => toast.error(errMsg(e)));

export default function FinanceReportsPage() {
  return (
    <>
      <PageHeader title="Financial reports" subtitle="Cash basis: income when money is received, expenses when money is paid." />
      <Tabs.Root defaultValue="ie">
        <Tabs.List className="mb-4 flex flex-wrap gap-1 border-b border-border no-print">
          <Tabs.Trigger value="ie" className={tabCls}>Income & expenditure</Tabs.Trigger>
          <Tabs.Trigger value="month" className={tabCls}>Monthly statement</Tabs.Trigger>
          <Tabs.Trigger value="annual" className={tabCls}>Annual report</Tabs.Trigger>
          <Tabs.Trigger value="position" className={tabCls}>Receivable & payable</Tabs.Trigger>
        </Tabs.List>
        <Tabs.Content value="ie"><IncomeExpenditure /></Tabs.Content>
        <Tabs.Content value="month"><MonthlyStatement /></Tabs.Content>
        <Tabs.Content value="annual"><Annual /></Tabs.Content>
        <Tabs.Content value="position"><Position /></Tabs.Content>
      </Tabs.Root>
    </>
  );
}

function IEStatement({ d, cur }: { d: any; cur: string }) {
  const surplus = Number(d.surplus);
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {([["Income", d.income, d.total_income], ["Expenditure", d.expenses, d.total_expenses]] as const).map(([title, rows, total]) => (
        <Card key={title}>
          <CardHeader><CardTitle>{title}</CardTitle></CardHeader>
          <CardContent>
            <table className="w-full text-sm">
              <tbody className="divide-y divide-border">
                {rows.map((r: any) => <tr key={r.name}><td className="py-1.5">{r.name}</td><td className="num text-end">{money(r.amount, cur)}</td></tr>)}
                {rows.length === 0 && <tr><td className="py-3 text-center text-muted" colSpan={2}>Nothing recorded</td></tr>}
              </tbody>
              <tfoot><tr className="border-t-2 border-border font-semibold"><td className="pt-2">Total {title.toLowerCase()}</td><td className="num pt-2 text-end">{money(total, cur)}</td></tr></tfoot>
            </table>
          </CardContent>
        </Card>
      ))}
      <Card className="p-4 lg:col-span-2">
        <div className="flex items-center justify-between">
          <p className="font-medium">{surplus < 0 ? "Deficit" : "Surplus"} for the period</p>
          <p className={`num text-xl font-semibold ${surplus < 0 ? "text-danger" : ""}`}>{money(Math.abs(surplus), cur)}</p>
        </div>
      </Card>
    </div>
  );
}

function IncomeExpenditure() {
  const { me, can } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const [start, setStart] = useState(monthStart());
  const [end, setEnd] = useState(isoToday());
  const qs = `start=${start}&end=${end}`;
  const { data, isLoading, error } = useQuery({ queryKey: ["fin-report", "ie", qs], queryFn: () => api<any>(`/finance/reports/income-expenditure?${qs}`), retry: false });
  return (
    <>
      <div className="mb-4 flex flex-wrap items-end gap-2 no-print">
        <Field label="From"><Input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
        <Field label="To"><Input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
        <div className="ms-auto flex gap-2">
          {can("finance.print") && <Button variant="outline" onClick={() => openFile(`/finance/reports/income-expenditure?${qs}&format=pdf`).catch((e) => toast.error(errMsg(e)))}><FileText /> PDF</Button>}
          {can("finance.export") && <Button variant="outline" onClick={() => download(`/finance/reports/income-expenditure?${qs}&format=xlsx`, `income_expenditure_${start}_${end}.xlsx`)}><Download /> Excel</Button>}
        </div>
      </div>
      {error && <p className="text-sm text-danger">{errMsg(error)}</p>}
      {isLoading ? <Skeleton className="h-64" /> : data && <IEStatement d={data} cur={cur} />}
    </>
  );
}

function MonthlyStatement() {
  const { me } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const [period, setPeriod] = useState(currentPeriod());
  const { data, isLoading } = useQuery({ queryKey: ["fin-report", "month", period], queryFn: () => api<any>(`/finance/reports/monthly-statement?period=${period}`), enabled: /^\d{4}-\d{2}$/.test(period) });
  return (
    <>
      <div className="mb-4 flex flex-wrap items-end gap-2 no-print">
        <Field label="Month"><Input type="month" value={period} onChange={(e) => setPeriod(e.target.value)} /></Field>
        <Button variant="outline" className="ms-auto" onClick={() => window.print()}><Printer /> Print</Button>
      </div>
      {isLoading || !data ? <Skeleton className="h-64" /> : (
        <div className="space-y-4">
          <Card>
            <CardHeader><CardTitle>Cash & bank movement</CardTitle></CardHeader>
            <CardContent className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-xs text-muted"><tr><th className="pb-2 text-start font-medium">Account</th><th className="text-end font-medium">Opening</th><th className="text-end font-medium">Movement</th><th className="text-end font-medium">Closing</th></tr></thead>
                <tbody className="divide-y divide-border">
                  {data.accounts.map((a: any) => (
                    <tr key={a.id}><td className="py-1.5">{a.name}</td><td className="num text-end">{money(a.opening, cur)}</td>
                      <td className={`num text-end ${Number(a.movement) < 0 ? "text-danger" : ""}`}>{Number(a.movement) > 0 ? "+" : ""}{money(a.movement, "")}</td>
                      <td className="num text-end font-medium">{money(a.closing, cur)}</td></tr>
                  ))}
                </tbody>
              </table>
            </CardContent>
          </Card>
          <IEStatement d={data.income_expenditure} cur={cur} />
          <PositionCards d={data.position} cur={cur} />
        </div>
      )}
    </>
  );
}

function Annual() {
  const { me, can } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const [fy, setFy] = useState("");
  const qs = fy ? `?fy_start=${fy}-01` : "";
  const { data, isLoading } = useQuery({ queryKey: ["fin-report", "annual", fy], queryFn: () => api<any>(`/finance/reports/annual${qs}`) });
  const label = (p: string) => new Date(`${p}-01T00:00:00`).toLocaleString("en", { month: "short" });
  const chart = data?.months.map((m: any) => ({ month: m.period, Income: Number(m.income), Expenditure: Number(m.expenses) }));
  return (
    <>
      <div className="mb-4 flex flex-wrap items-end gap-2 no-print">
        <Field label="Financial year starting" hint="Defaults to the current financial year"><Input type="month" value={fy || (data?.fy_start ?? "").slice(0, 7)} onChange={(e) => setFy(e.target.value)} /></Field>
        {can("finance.export") && <Button variant="outline" className="ms-auto" onClick={() => download(`/finance/reports/annual${qs ? `${qs}&` : "?"}format=xlsx`, `annual_report.xlsx`)}><Download /> Excel</Button>}
      </div>
      {isLoading || !data ? <Skeleton className="h-72" /> : (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-3">
            {[["Total income", data.total_income], ["Total expenditure", data.total_expenses], [Number(data.surplus) < 0 ? "Deficit" : "Surplus", Math.abs(Number(data.surplus))]].map(([l, v]) => (
              <Card key={l as string} className="p-4"><p className="text-xs text-muted">{l}</p><p className="num mt-1 text-xl font-semibold">{money(v, cur)}</p></Card>
            ))}
          </div>
          <Card>
            <CardHeader><CardTitle>Income and expenditure by month</CardTitle></CardHeader>
            <CardContent className="h-72">
              <ResponsiveContainer>
                <BarChart data={chart} margin={{ left: 0, right: 8, top: 8 }} barCategoryGap="24%" barGap={2}>
                  <CartesianGrid vertical={false} stroke="var(--border)" />
                  <XAxis dataKey="month" tick={axis} tickLine={false} axisLine={false} tickFormatter={label} />
                  <YAxis tick={axis} tickLine={false} axisLine={false} width={48} tickFormatter={(v: number) => (v >= 1000 ? `${Math.round(v / 1000)}k` : String(v))} />
                  <Tooltip cursor={{ fill: "var(--surface-2)" }} content={({ active, payload, label: l }: any) => active && payload?.length ? (
                    <div className="rounded-lg border border-border bg-surface px-3 py-2 text-xs shadow-md">
                      <p className="mb-1 text-muted">{new Date(`${l}-01T00:00:00`).toLocaleString("en", { month: "long", year: "numeric" })}</p>
                      {payload.map((p: any) => <p key={p.dataKey} className="flex items-center gap-2"><span className="size-2 rounded-sm" style={{ background: p.color }} />{p.dataKey}<span className="num ms-auto ps-3 font-semibold">{money(p.value, cur)}</span></p>)}
                    </div>) : null} />
                  <Legend itemSorter={null} verticalAlign="top" align="right" iconType="square" iconSize={10} wrapperStyle={{ fontSize: 12, color: "var(--text)", paddingBottom: 8 }} />
                  <Bar dataKey="Income" fill="var(--series-1)" radius={[4, 4, 0, 0]} maxBarSize={18} />
                  <Bar dataKey="Expenditure" fill="var(--series-2)" radius={[4, 4, 0, 0]} maxBarSize={18} />
                </BarChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>By category</CardTitle></CardHeader>
            <CardContent className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="text-muted"><tr><th className="pb-2 text-start font-medium">Category</th>{data.months.map((m: any) => <th key={m.period} className="text-end font-medium">{label(m.period)}</th>)}<th className="text-end font-medium">Total</th></tr></thead>
                <tbody className="divide-y divide-border">
                  {data.categories.map((c: any) => (
                    <tr key={`${c.type}-${c.name}`}><td className="py-1.5 pe-2 whitespace-nowrap"><span className="text-muted">{c.type === "income" ? "Income · " : "Expense · "}</span>{c.name}</td>
                      {c.months.map((v: string, i: number) => <td key={i} className="num px-1 text-end">{Number(v) ? money(v, "") : "—"}</td>)}
                      <td className="num ps-2 text-end font-semibold">{money(c.total, "")}</td></tr>
                  ))}
                  <tr className="font-semibold"><td className="py-1.5">Surplus / (deficit)</td>{data.months.map((m: any) => <td key={m.period} className={`num px-1 text-end ${Number(m.surplus) < 0 ? "text-danger" : ""}`}>{money(m.surplus, "")}</td>)}<td className="num ps-2 text-end">{money(data.surplus, "")}</td></tr>
                </tbody>
              </table>
              {data.categories.length === 0 && <p className="py-4 text-center text-sm text-muted">Nothing recorded in this financial year.</p>}
            </CardContent>
          </Card>
        </div>
      )}
    </>
  );
}

function PositionCards({ d, cur }: { d: any; cur: string }) {
  const aging = d.receivable.fee_aging;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader><CardTitle>Receivable · {money(Number(d.receivable.fees) + Number(d.receivable.staff_advances), cur)}</CardTitle></CardHeader>
        <CardContent className="text-sm">
          <div className="flex justify-between py-1"><span>Student fees outstanding</span><b className="num">{money(d.receivable.fees, cur)}</b></div>
          <ul className="ms-3 border-s border-border ps-3 text-xs text-muted">
            {[["not_due", "Not yet due"], ["0-30", "1–30 days late"], ["31-60", "31–60 days"], ["61-90", "61–90 days"], ["90+", "Over 90 days"]].map(([k, l]) => <li key={k} className="flex justify-between py-0.5"><span>{l}</span><span className="num">{money(aging[k], cur)}</span></li>)}
          </ul>
          <div className="flex justify-between py-1"><span>Staff advances & loans</span><b className="num">{money(d.receivable.staff_advances, cur)}</b></div>
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Payable · {money(Number(d.payable.bills) + Number(d.payable.salaries), cur)}</CardTitle></CardHeader>
        <CardContent className="text-sm">
          <div className="flex justify-between py-1"><span>Salaries approved, not paid</span><b className="num">{money(d.payable.salaries, cur)}</b></div>
          <div className="flex justify-between py-1"><span>Supplier bills</span><b className="num">{money(d.payable.bills, cur)}</b></div>
          <ul className="ms-3 border-s border-border ps-3 text-xs">
            {d.payable.bill_list.map((b: any) => <li key={b.id} className="flex justify-between gap-2 py-0.5"><span className="text-muted">{b.bill_no} · {b.vendor} · due <span className={b.overdue ? "text-danger" : ""}>{fmtDate(b.due_date)}</span></span><span className="num">{money(b.balance, cur)}</span></li>)}
          </ul>
        </CardContent>
      </Card>
    </div>
  );
}

function Position() {
  const { me } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const [asOf, setAsOf] = useState(isoToday());
  const { data } = useQuery({ queryKey: ["fin-report", "position", asOf], queryFn: () => api<any>(`/finance/reports/receivables-payables?as_of=${asOf}`) });
  return (
    <>
      <div className="mb-4 flex items-end gap-2 no-print">
        <Field label="As of"><Input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} /></Field>
        <Button variant="outline" className="ms-auto" onClick={() => window.print()}><Printer /> Print</Button>
      </div>
      {data ? <PositionCards d={data} cur={cur} /> : <Skeleton className="h-48" />}
    </>
  );
}
