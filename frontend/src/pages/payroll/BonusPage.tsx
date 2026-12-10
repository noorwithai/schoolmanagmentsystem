import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, PlusCircle, Save, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, CardHeader, CardTitle, Empty, Field, Input, PageHeader, Select, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";
import { money } from "@/lib/utils";

const METRIC = { manual: "Score entered each month (e.g. result %)", teacher_attendance: "Staff attendance % (automatic)" } as const;
const APPLIES = { teaching: "Teaching staff", non_teaching: "Non-teaching staff", all: "All staff" } as const;

function lastMonth() {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function tierText(s: any) {
  return s.tiers.map((t: any) => `${Number(t.threshold_percent)}% → ${s.amount_type === "percent_of_basic" ? `${Number(t.amount)}% of basic` : money(t.amount)}`).join(" · ");
}

export default function BonusPage() {
  const { can } = useAuth();
  const { data, isLoading } = useQuery({ queryKey: ["bonus-schemes"], queryFn: () => api<any[]>("/payroll/bonus-schemes") });
  const [edit, setEdit] = useState<any>(null);
  const [scoreFor, setScoreFor] = useState<number | null>(null);
  useEffect(() => { if (scoreFor == null && data?.length) setScoreFor(data[0].id); }, [data, scoreFor]);
  return (
    <>
      <PageHeader title="Performance bonus" subtitle="Bonus schemes are added to payslips automatically when a payroll is generated or recalculated."
        actions={can("payroll.edit") && <Button onClick={() => setEdit({})}><PlusCircle /> New scheme</Button>} />
      {isLoading ? <Skeleton className="h-40" /> : (
        <div className="mb-6 grid gap-4 lg:grid-cols-2">
          {data?.map((s) => (
            <Card key={s.id} className="p-4">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <p className="font-medium">{s.name} {!s.is_active && <Badge>inactive</Badge>}</p>
                  <p className="text-xs text-muted">{s.category} · {APPLIES[s.applies_to as keyof typeof APPLIES]} · {METRIC[s.metric as keyof typeof METRIC]}</p>
                </div>
                {can("payroll.edit") && <Button size="icon-sm" variant="ghost" aria-label={`Edit ${s.name}`} onClick={() => setEdit(s)}><Pencil /></Button>}
              </div>
              <p className="mt-2 text-sm">{tierText(s)}</p>
              <p className="mt-1 text-xs text-muted">
                {s.formula === "step" ? "Pays the highest tier reached." : "Pays the tier amount scaled by the exact score (e.g. 85% earns 85% of the 80% tier)."}
                {s.min_service_months > 0 && ` Needs ${s.min_service_months} month(s) of service.`}
                {s.min_attendance_percent > 0 && ` Needs ${s.min_attendance_percent}% attendance.`}
              </p>
              {s.description && <p className="mt-1 text-xs text-muted">{s.description}</p>}
            </Card>
          ))}
        </div>
      )}
      {data && data.length > 0 && <Scores schemes={data} schemeId={scoreFor} setSchemeId={setScoreFor} />}
      {edit && <SchemeDialog value={edit} onClose={() => setEdit(null)} />}
    </>
  );
}

function Scores({ schemes, schemeId, setSchemeId }: { schemes: any[]; schemeId: number | null; setSchemeId: (n: number) => void }) {
  const { me, can } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const qc = useQueryClient();
  const [period, setPeriod] = useState(lastMonth());
  const { data, isLoading, error } = useQuery({ queryKey: ["bonus-scores", schemeId, period], queryFn: () => api<any>(`/payroll/bonus-schemes/${schemeId}/scores?period=${period}`), enabled: !!schemeId && /^\d{4}-\d{2}$/.test(period), retry: false });
  const [draft, setDraft] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (data) setDraft(Object.fromEntries(data.employees.map((e: any) => [e.employee_id, e.score ?? ""]))); }, [data]);
  const manual = data?.scheme.metric === "manual";
  const editable = manual && can("payroll.edit");
  const changed = data?.employees.filter((e: any) => (draft[e.employee_id] ?? "") !== (e.score ?? "")) ?? [];
  const invalid = changed.some((e: any) => draft[e.employee_id] !== "" && !(Number(draft[e.employee_id]) >= 0 && Number(draft[e.employee_id]) <= 100));
  return (
    <Card>
      <CardHeader><CardTitle>Monthly scores and bonus preview</CardTitle></CardHeader>
      <CardContent>
        <div className="mb-3 flex flex-wrap items-end gap-2">
          <Field label="Scheme"><Select className="w-64" value={schemeId ?? ""} onChange={(e) => setSchemeId(Number(e.target.value))}>{schemes.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</Select></Field>
          <Field label="Month"><Input type="month" value={period} onChange={(e) => setPeriod(e.target.value)} /></Field>
          {editable && <Button className="ms-auto" loading={busy} disabled={!changed.length || invalid} onClick={async () => {
            setBusy(true);
            try {
              await api(`/payroll/bonus-schemes/${schemeId}/scores`, { method: "PUT", body: { period, scores: changed.map((e: any) => ({ employee_id: e.employee_id, score: draft[e.employee_id] === "" ? null : draft[e.employee_id] })) } });
              toast.success("Scores saved. Recalculate the draft payroll to apply them.");
              qc.invalidateQueries({ queryKey: ["bonus-scores"] });
            } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
          }}><Save /> Save {changed.length > 0 && `${changed.length} change(s)`}</Button>}
        </div>
        {error && <p className="text-sm text-danger">{errMsg(error)}</p>}
        {isLoading ? <Skeleton className="h-40" /> : data && (data.employees.length === 0 ? <Empty title="No eligible staff for this month" /> : (
          <table className="w-full text-sm">
            <thead className="text-xs text-muted"><tr><th className="pb-2 text-start font-medium">Employee</th><th className="text-end font-medium">Service</th><th className="text-end font-medium">Attendance</th><th className="text-end font-medium">{manual ? "Score %" : "Metric"}</th><th className="text-end font-medium">Bonus</th></tr></thead>
            <tbody className="divide-y divide-border">
              {data.employees.map((e: any) => (
                <tr key={e.employee_id}>
                  <td className="py-1.5"><p className="font-medium">{e.full_name}</p><p className="text-xs text-muted">{e.designation}</p></td>
                  <td className="num text-end">{e.service_months} mo</td>
                  <td className="num text-end">{e.attendance_percent != null ? `${Number(e.attendance_percent)}%` : "—"}</td>
                  <td className="text-end">{editable
                    ? <Input type="number" min="0" max="100" step="0.01" aria-label={`Score for ${e.full_name}`} className="ms-auto h-8 w-24 text-end" value={draft[e.employee_id] ?? ""} onChange={(ev) => setDraft({ ...draft, [e.employee_id]: ev.target.value })} />
                    : <span className="num">{manual ? (e.score != null ? `${Number(e.score)}%` : "—") : "automatic"}</span>}</td>
                  <td className="text-end"><p className="num font-medium">{Number(e.bonus) ? money(e.bonus, cur) : "—"}</p>{e.explanation && <p className="text-xs text-muted">{e.explanation}</p>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ))}
        <p className="mt-3 text-xs text-muted">The bonus column shows saved scores. Bonuses reach payslips when that month's draft payroll is generated or recalculated; an approved payroll must be reopened first.</p>
      </CardContent>
    </Card>
  );
}

function SchemeDialog({ value, onClose }: { value: any; onClose: () => void }) {
  const { me } = useAuth();
  const qc = useQueryClient();
  const [f, setF] = useState<any>({
    name: "", category: "Performance", metric: "manual", applies_to: "teaching", formula: "step", amount_type: "percent_of_basic",
    min_service_months: 0, min_attendance_percent: 0, description: "", is_active: true,
    tiers: [{ threshold_percent: "60", amount: "5" }, { threshold_percent: "80", amount: "10" }, { threshold_percent: "100", amount: "20" }],
    ...value,
  });
  const [busy, setBusy] = useState(false);
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const tierUpd = (i: number, patch: any) => setF({ ...f, tiers: f.tiers.map((t: any, j: number) => (j === i ? { ...t, ...patch } : t)) });
  const ths = f.tiers.map((t: any) => Number(t.threshold_percent));
  const valid = f.name.trim().length >= 3 && f.tiers.length > 0 && new Set(ths).size === ths.length &&
    f.tiers.every((t: any) => Number(t.threshold_percent) > 0 && Number(t.threshold_percent) <= 100 && Number(t.amount) >= 0);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="lg" title={value.id ? `Edit ${value.name}` : "New bonus scheme"}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!valid} onClick={async () => {
        setBusy(true);
        try {
          const body = { name: f.name.trim(), category: f.category, metric: f.metric, applies_to: f.applies_to, formula: f.formula, amount_type: f.amount_type,
            min_service_months: Number(f.min_service_months), min_attendance_percent: Number(f.min_attendance_percent), description: f.description || null, is_active: f.is_active,
            tiers: f.tiers.map((t: any) => ({ threshold_percent: String(t.threshold_percent), amount: String(t.amount) })) };
          await api(value.id ? `/payroll/bonus-schemes/${value.id}` : "/payroll/bonus-schemes", { method: value.id ? "PUT" : "POST", body });
          toast.success("Bonus scheme saved"); qc.invalidateQueries({ queryKey: ["bonus-schemes"] }); qc.invalidateQueries({ queryKey: ["bonus-scores"] }); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Name" required><Input value={f.name} onChange={set("name")} /></Field>
        <Field label="Performance category"><Input value={f.category} onChange={set("category")} placeholder="e.g. Results, Attendance" /></Field>
        <Field label="Measured by"><Select value={f.metric} onChange={set("metric")}>{Object.entries(METRIC).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
        <Field label="Applies to"><Select value={f.applies_to} onChange={set("applies_to")}>{Object.entries(APPLIES).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
        <Field label="Calculation"><Select value={f.formula} onChange={set("formula")}><option value="step">Step: highest tier reached</option><option value="linear">Linear: tier amount × score</option></Select></Field>
        <Field label="Bonus amount is"><Select value={f.amount_type} onChange={set("amount_type")}><option value="percent_of_basic">% of basic salary</option><option value="fixed">Fixed amount</option></Select></Field>
        <Field label="Minimum service (months)"><Input type="number" min="0" value={f.min_service_months} onChange={set("min_service_months")} /></Field>
        <Field label="Minimum attendance %"><Input type="number" min="0" max="100" value={f.min_attendance_percent} onChange={set("min_attendance_percent")} /></Field>
        <div className="sm:col-span-2">
          <p className="mb-1.5 text-sm font-medium">Tiers</p>
          {f.tiers.map((t: any, i: number) => (
            <div key={i} className="mb-2 flex items-center gap-2 text-sm">
              <span className="text-muted">Score at least</span>
              <Input className="w-24" type="number" min="1" max="100" aria-label="Threshold %" value={t.threshold_percent} onChange={(e) => tierUpd(i, { threshold_percent: e.target.value })} />
              <span className="text-muted">% pays</span>
              <Input className="w-28" type="number" min="0" aria-label="Bonus amount" value={t.amount} onChange={(e) => tierUpd(i, { amount: e.target.value })} />
              <span className="text-muted">{f.amount_type === "percent_of_basic" ? "% of basic" : me?.school.currency ?? "PKR"}</span>
              <Button size="icon" variant="ghost" aria-label="Remove tier" disabled={f.tiers.length === 1} onClick={() => setF({ ...f, tiers: f.tiers.filter((_: any, j: number) => j !== i) })}><Trash2 /></Button>
            </div>
          ))}
          {new Set(ths).size !== ths.length && <p className="text-xs text-danger">Each tier needs a different threshold.</p>}
          {f.tiers.length < 10 && <Button size="sm" variant="outline" onClick={() => setF({ ...f, tiers: [...f.tiers, { threshold_percent: "", amount: "" }] })}>Add tier</Button>}
        </div>
        <Field label="Description" className="sm:col-span-2"><Input value={f.description ?? ""} onChange={set("description")} /></Field>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> Active</label>
      </div>
    </Dialog>
  );
}
