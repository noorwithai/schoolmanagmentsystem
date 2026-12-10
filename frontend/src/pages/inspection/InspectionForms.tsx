import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Pencil, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, Field, Input, Select, Skeleton, Textarea } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useSubjects } from "@/lib/exams";
import { errMsg, useSectionOptions } from "@/lib/hooks";
import { useEmployees } from "@/lib/staff";
import { cn, isoToday } from "@/lib/utils";

export type Item = { id?: number; seq?: number; label: string; category: string; kind: "rating" | "yes_no" | "percent"; max_score: number; is_active: boolean };
export type Template = { id: number; name: string; frequency: "daily" | "weekly" | "monthly"; is_active: boolean; items: Item[] };
type Score = { score: string; remark: string };

/** Record or edit one inspection: scores per item (blank = not applicable), with a live percentage. */
export function InspectionDialog({ template, recordId, onClose, onDone }: { template: Template; recordId?: number; onClose: () => void; onDone: () => void }) {
  const { can } = useAuth();
  const sections = useSectionOptions();
  const emps = useEmployees(can("employees.view"));
  const subjects = useSubjects();
  const rec = useQuery({ queryKey: ["inspection", recordId], queryFn: () => api<any>(`/inspection/records/${recordId}`), enabled: !!recordId });
  const [f, setF] = useState({ inspection_date: isoToday(), section_id: "", employee_id: "", subject_id: "", remarks: "" });
  const [scores, setScores] = useState<Record<number, Score>>({});
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!rec.data) return;
    const r = rec.data;
    setF({ inspection_date: r.inspection_date, section_id: String(r.section_id ?? ""), employee_id: String(r.employee_id ?? ""), subject_id: String(r.subject_id ?? ""), remarks: r.remarks ?? "" });
    setScores(Object.fromEntries(Object.entries(r.scores as Record<string, { score: string | null; remark: string | null }>).map(([k, v]) => [Number(k), { score: v.score == null ? "" : String(Number(v.score)), remark: v.remark ?? "" }])));
  }, [rec.data]);
  const items = template.items.filter((i) => i.is_active || scores[i.id!]?.score);
  const readOnly = !!recordId && !can("inspection.edit");
  let got = 0, n = 0;
  const invalid: number[] = [];
  for (const it of items) {
    const v = scores[it.id!]?.score;
    if (v === undefined || v === "") continue;
    const x = Number(v);
    if (Number.isNaN(x) || x < 0 || x > it.max_score) { invalid.push(it.id!); continue; }
    got += x / it.max_score; n += 1;
  }
  const pct = n ? Math.round((got / n) * 10000) / 100 : null;
  const set = (id: number, patch: Partial<Score>) => setScores({ ...scores, [id]: { ...(scores[id] ?? { score: "", remark: "" }), ...patch } });
  const save = async () => {
    setBusy(true);
    try {
      const body = { template_id: template.id, inspection_date: f.inspection_date, section_id: f.section_id ? Number(f.section_id) : null,
        employee_id: f.employee_id ? Number(f.employee_id) : null, subject_id: f.subject_id ? Number(f.subject_id) : null, remarks: f.remarks || null,
        scores: Object.fromEntries(Object.entries(scores).map(([k, v]) => [k, { score: v.score === "" ? null : Number(v.score), remark: v.remark || null }])) };
      const r = await api<any>(recordId ? `/inspection/records/${recordId}` : "/inspection/records", { method: recordId ? "PUT" : "POST", body });
      toast.success(`Saved · ${Number(r.percent)}%`); onDone(); onClose();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  if (recordId && !rec.data) return <Dialog open onOpenChange={onClose} title={template.name}><Skeleton className="h-48" /></Dialog>;
  return (
    <Dialog open onOpenChange={onClose} title={recordId ? `${template.name} · ${rec.data?.inspector ?? ""}` : template.name} size="xl"
      footer={<><span className="mr-auto self-center text-sm">Score <b className="num">{pct ?? "—"}{pct != null && "%"}</b> <span className="text-muted">({n} of {items.length} items scored; blank = not applicable)</span></span>
        {!readOnly && <Button loading={busy} disabled={!n || invalid.length > 0 || (!f.section_id && !f.employee_id)} onClick={save}>Save</Button>}</>}>
      <div className="grid gap-3 sm:grid-cols-4">
        <Field label="Date" required><Input type="date" max={isoToday()} value={f.inspection_date} disabled={readOnly} onChange={(e) => setF({ ...f, inspection_date: e.target.value })} /></Field>
        <Field label="Teacher" hint="A teacher, a class or both">
          <Select value={f.employee_id} disabled={readOnly || !emps.data} onChange={(e) => setF({ ...f, employee_id: e.target.value })}>
            <option value="">—</option>{emps.data?.filter((e) => e.employee_type === "teaching").map((e) => <option key={e.id} value={e.id}>{e.full_name}</option>)}
          </Select>
        </Field>
        <Field label="Class"><Select value={f.section_id} disabled={readOnly} onChange={(e) => setF({ ...f, section_id: e.target.value })}><option value="">—</option>{sections.options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</Select></Field>
        <Field label="Subject"><Select value={f.subject_id} disabled={readOnly} onChange={(e) => setF({ ...f, subject_id: e.target.value })}><option value="">—</option>{subjects.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</Select></Field>
      </div>
      <table className="mt-4 w-full text-sm">
        <thead><tr className="text-left text-xs text-muted"><th className="py-1">Item</th><th className="w-40">Score</th><th>Remark</th></tr></thead>
        <tbody>
          {items.map((it) => {
            const v = scores[it.id!] ?? { score: "", remark: "" };
            const bad = invalid.includes(it.id!);
            return (
              <tr key={it.id} className="border-t border-border">
                <td className="py-2 pr-2">{it.label}<span className="ml-1.5 text-xs text-muted">{it.category.replace("_", " ")}</span>{!it.is_active && <Badge className="ml-1">retired</Badge>}</td>
                <td className="pr-2">
                  {it.kind === "yes_no" ? (
                    <div className="flex gap-1" role="radiogroup" aria-label={it.label}>
                      {[["1", "Yes"], ["0", "No"], ["", "N/A"]].map(([val, l]) => (
                        <button key={l} type="button" role="radio" aria-checked={v.score === val} disabled={readOnly} onClick={() => set(it.id!, { score: val })}
                          className={cn("rounded-md border px-2.5 py-1 text-xs", v.score === val ? "border-primary bg-primary-soft text-primary" : "border-border text-muted")}>{l}</button>
                      ))}
                    </div>
                  ) : (
                    <div className="flex items-center gap-1">
                      <Input type="number" min={0} max={it.max_score} className={cn("w-20 text-right", bad && "border-danger")} value={v.score} disabled={readOnly} aria-label={it.label} aria-invalid={bad} onChange={(e) => set(it.id!, { score: e.target.value })} />
                      <span className="text-xs text-muted">/ {it.max_score}{it.kind === "percent" && "%"}</span>
                    </div>
                  )}
                </td>
                <td><Input value={v.remark} maxLength={200} disabled={readOnly} aria-label={`Remark for ${it.label}`} onChange={(e) => set(it.id!, { remark: e.target.value })} /></td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {invalid.length > 0 && <p role="alert" className="mt-2 text-sm text-danger">Scores in red are outside the allowed range.</p>}
      <Field label="Remarks" className="mt-3"><Textarea value={f.remarks} disabled={readOnly} maxLength={3000} onChange={(e) => setF({ ...f, remarks: e.target.value })} /></Field>
    </Dialog>
  );
}

export function ChecklistsTab() {
  const { can } = useAuth();
  const q = useQuery({ queryKey: ["insp-templates"], queryFn: () => api<Template[]>("/inspection/templates") });
  const [edit, setEdit] = useState<Partial<Template> | null>(null);
  if (!q.data) return <Skeleton className="h-48" />;
  return (
    <div className="grid gap-3">
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted">Items scored on a scale, as yes/no, or as a percentage. A removed item that already has scores is retired so old reports stay readable.</p>
        {can("inspection.create") && <Button variant="outline" onClick={() => setEdit({ name: "", frequency: "daily", is_active: true, items: [{ label: "", category: "general", kind: "rating", max_score: 5, is_active: true }] })}><Plus /> New checklist</Button>}
      </div>
      <div className="grid gap-3 lg:grid-cols-3">
        {q.data.map((t) => (
          <Card key={t.id}>
            <CardContent className="pt-4">
              <div className="flex items-start justify-between gap-2">
                <div><p className="font-medium">{t.name}</p><p className="text-xs text-muted">{t.frequency} · {t.items.filter((i) => i.is_active).length} items{!t.is_active && " · not in use"}</p></div>
                {can("inspection.edit") && <Button size="icon-sm" variant="ghost" aria-label={`Edit ${t.name}`} onClick={() => setEdit(t)}><Pencil /></Button>}
              </div>
              <ol className="mt-2 list-decimal space-y-0.5 pl-5 text-sm">
                {t.items.filter((i) => i.is_active).map((i) => <li key={i.id}>{i.label} <span className="text-xs text-muted">({i.kind === "yes_no" ? "yes/no" : i.kind === "percent" ? "%" : `0–${i.max_score}`})</span></li>)}
              </ol>
            </CardContent>
          </Card>
        ))}
      </div>
      {edit && <TemplateDialog value={edit} onClose={() => setEdit(null)} />}
    </div>
  );
}

function TemplateDialog({ value, onClose }: { value: Partial<Template>; onClose: () => void }) {
  const qc = useQueryClient();
  const [f, setF] = useState({ name: value.name ?? "", frequency: value.frequency ?? "daily", is_active: value.is_active ?? true });
  const [items, setItems] = useState<Item[]>(value.items?.map((i) => ({ ...i })) ?? []);
  const [busy, setBusy] = useState(false);
  const set = (i: number, patch: Partial<Item>) => setItems(items.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const move = (i: number, d: -1 | 1) => { const n = [...items]; [n[i], n[i + d]] = [n[i + d], n[i]]; setItems(n); };
  const bad = items.some((i) => i.label.trim().length < 2 || (i.kind === "rating" && !(i.max_score >= 1 && i.max_score <= 100)));
  const save = async () => {
    setBusy(true);
    try {
      await api(value.id ? `/inspection/templates/${value.id}` : "/inspection/templates", { method: value.id ? "PUT" : "POST",
        body: { ...f, items: items.map((i) => ({ id: i.id ?? null, label: i.label.trim(), category: i.category.trim() || "general", kind: i.kind, max_score: Number(i.max_score), is_active: i.is_active })) } });
      toast.success("Checklist saved"); qc.invalidateQueries({ queryKey: ["insp-templates"] }); onClose();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={onClose} title={value.id ? `Edit ${value.name}` : "New checklist"} size="xl"
      footer={<Button loading={busy} disabled={f.name.trim().length < 2 || !items.length || bad} onClick={save}>Save</Button>}>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Name" required><Input value={f.name} maxLength={100} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="How often"><Select value={f.frequency} onChange={(e) => setF({ ...f, frequency: e.target.value as Template["frequency"] })}><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option></Select></Field>
        <label className="flex items-center gap-2 self-end pb-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> In use</label>
      </div>
      <div className="mt-4 grid gap-2">
        {items.map((it, i) => (
          <div key={it.id ?? `n${i}`} className={cn("grid grid-cols-[1fr_8rem_7rem_5rem_auto] items-center gap-2", !it.is_active && "opacity-60")}>
            <Input value={it.label} maxLength={150} placeholder="What is checked" aria-label="Item" onChange={(e) => set(i, { label: e.target.value })} />
            <Input value={it.category} maxLength={30} placeholder="Category" aria-label="Category" onChange={(e) => set(i, { category: e.target.value })} />
            <Select value={it.kind} aria-label="Scale" onChange={(e) => set(i, { kind: e.target.value as Item["kind"], max_score: e.target.value === "percent" ? 100 : e.target.value === "yes_no" ? 1 : 5 })}><option value="rating">Score</option><option value="yes_no">Yes / no</option><option value="percent">Percent</option></Select>
            <Input type="number" min={1} max={100} value={it.max_score} disabled={it.kind !== "rating"} aria-label="Out of" onChange={(e) => set(i, { max_score: Number(e.target.value) })} />
            <div className="flex">
              <Button size="icon-sm" variant="ghost" disabled={i === 0} onClick={() => move(i, -1)} aria-label="Move up"><ArrowUp /></Button>
              <Button size="icon-sm" variant="ghost" disabled={i === items.length - 1} onClick={() => move(i, 1)} aria-label="Move down"><ArrowDown /></Button>
              {it.is_active
                ? <Button size="icon-sm" variant="ghost" onClick={() => setItems(items.filter((_, j) => j !== i))} aria-label="Remove"><Trash2 className="text-danger" /></Button>
                : <Button size="sm" variant="ghost" onClick={() => set(i, { is_active: true })}>Restore</Button>}
            </div>
          </div>
        ))}
      </div>
      <Button size="sm" variant="ghost" className="mt-2" onClick={() => setItems([...items, { label: "", category: "general", kind: "rating", max_score: 5, is_active: true }])}><Plus /> Add item</Button>
      <p className="mt-2 text-xs text-muted">Category “syllabus” with a percent scale feeds the syllabus completion figure in the teacher performance report.</p>
    </Dialog>
  );
}
