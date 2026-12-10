import * as Tabs from "@radix-ui/react-tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Star, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Badge, Card, Field, Input, PageHeader, Select, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { num, useExamTypes, useScales, type BandT, type ExamTypeT, type ScaleT } from "@/lib/exams";
import { errMsg } from "@/lib/hooks";
import { tabCls } from "./ExamDetailPage";

export default function ExamSettingsPage() {
  return (
    <>
      <PageHeader title="Grading & report cards" subtitle="Grading scales, examination types and the report card layout" />
      <Tabs.Root defaultValue="scales">
        <Tabs.List className="mb-4 flex flex-wrap gap-1 border-b border-border">
          <Tabs.Trigger value="scales" className={tabCls}>Grading scales</Tabs.Trigger>
          <Tabs.Trigger value="types" className={tabCls}>Exam types</Tabs.Trigger>
          <Tabs.Trigger value="card" className={tabCls}>Report card</Tabs.Trigger>
        </Tabs.List>
        <Tabs.Content value="scales"><Scales /></Tabs.Content>
        <Tabs.Content value="types"><Types /></Tabs.Content>
        <Tabs.Content value="card"><ReportCard /></Tabs.Content>
      </Tabs.Root>
    </>
  );
}

function Scales() {
  const scales = useScales();
  const qc = useQueryClient();
  const [edit, setEdit] = useState<ScaleT | "new" | null>(null);
  const [del, setDel] = useState<ScaleT | null>(null);
  if (scales.isLoading) return <Skeleton className="h-40" />;
  return (
    <div className="space-y-3">
      <div className="flex justify-end"><Button onClick={() => setEdit("new")}><Plus /> New scale</Button></div>
      <div className="grid gap-3 md:grid-cols-2">
        {scales.data?.map((s) => (
          <Card key={s.id} className="p-4">
            <div className="mb-2 flex items-center gap-2">
              <p className="font-medium">{s.name}</p>
              {s.is_default && <Badge tone="primary"><Star className="size-3" /> default</Badge>}
              {!s.is_active && <Badge>inactive</Badge>}
              {s.gpa && <Badge tone="info">GPA</Badge>}
              <div className="ms-auto flex gap-1">
                <Button size="icon-sm" variant="ghost" aria-label={`Edit ${s.name}`} onClick={() => setEdit(s)}><Pencil /></Button>
                {!s.is_default && !s.used_by && <Button size="icon-sm" variant="ghost" aria-label={`Delete ${s.name}`} onClick={() => setDel(s)}><Trash2 /></Button>}
              </div>
            </div>
            <table className="w-full text-sm">
              <thead className="text-xs text-muted"><tr><th className="text-start font-medium">Grade</th><th className="text-start font-medium">From %</th><th className="text-start font-medium">GPA</th><th className="text-start font-medium">Remark</th></tr></thead>
              <tbody>{s.bands.map((b) => <tr key={b.grade}><td className={b.is_fail ? "text-danger" : "font-medium"}>{b.grade}</td><td className="num">{num(b.min_percent)}</td><td className="num">{b.gpa ?? "—"}</td><td className="text-muted">{b.remark}</td></tr>)}</tbody>
            </table>
            {s.used_by > 0 && <p className="mt-2 text-xs text-muted">Used by {s.used_by} exam(s). Compiled results keep their grades until compiled again.</p>}
          </Card>
        ))}
      </div>
      {edit && <ScaleDialog scale={edit === "new" ? null : edit} onClose={() => setEdit(null)} />}
      <ConfirmDialog open={!!del} onOpenChange={(o) => !o && setDel(null)} danger title={`Delete ${del?.name}?`} confirmLabel="Delete" message="The scale is not used by any exam."
        onConfirm={async () => { try { await api(`/exams/grading-scales/${del!.id}`, { method: "DELETE" }); toast.success("Scale deleted"); qc.invalidateQueries({ queryKey: ["grading-scales"] }); } catch (e) { toast.error(errMsg(e)); throw e; } }} />
    </div>
  );
}

function ScaleDialog({ scale, onClose }: { scale: ScaleT | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [name, setName] = useState(scale?.name ?? "");
  const [isDefault, setDefault] = useState(scale?.is_default ?? false);
  const [active, setActive] = useState(scale?.is_active ?? true);
  const [bands, setBands] = useState<BandT[]>(scale?.bands.map((b) => ({ ...b, min_percent: num(b.min_percent) })) ??
    [{ min_percent: "50", grade: "P", gpa: null, remark: "Pass", is_fail: false }, { min_percent: "0", grade: "F", gpa: null, remark: "Fail", is_fail: true }]);
  const [busy, setBusy] = useState(false);
  const upd = (i: number, k: keyof BandT, v: any) => setBands(bands.map((b, j) => (j === i ? { ...b, [k]: v } : b)));
  const mins = bands.map((b) => Number(b.min_percent));
  const err = !bands.some((b) => b.min_percent !== "" && Number(b.min_percent) === 0) ? "One grade must start at 0%"
    : new Set(mins).size !== mins.length ? "Starting percentages must differ"
    : new Set(bands.map((b) => b.grade.trim())).size !== bands.length || bands.some((b) => !b.grade.trim()) ? "Every grade needs a different name" : null;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="lg" title={scale ? `Edit ${scale.name}` : "New grading scale"}
      description="A percentage gets the grade of the highest row it reaches. Fill GPA for every row to show GPA on report cards."
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!!err || name.trim().length < 2} onClick={async () => {
        setBusy(true);
        try {
          const body = { name: name.trim(), is_default: isDefault, is_active: active, bands: [...bands].sort((a, b) => Number(b.min_percent) - Number(a.min_percent))
            .map((b) => ({ ...b, grade: b.grade.trim(), gpa: b.gpa === "" ? null : b.gpa, remark: b.remark || null })) };
          await api(scale ? `/exams/grading-scales/${scale.id}` : "/exams/grading-scales", { method: scale ? "PUT" : "POST", body });
          toast.success("Grading scale saved"); qc.invalidateQueries({ queryKey: ["grading-scales"] }); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button></>}>
      <div className="mb-3 grid gap-3 sm:grid-cols-2">
        <Field label="Name" required><Input value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <div className="flex items-end gap-4 pb-2 text-sm">
          <label className="flex items-center gap-2"><input type="checkbox" checked={isDefault} onChange={(e) => setDefault(e.target.checked)} /> Default for new exams</label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Active</label>
        </div>
      </div>
      <table className="w-full text-sm">
        <thead className="text-xs text-muted"><tr><th className="text-start font-medium">Grade</th><th className="text-start font-medium">From %</th><th className="text-start font-medium">GPA</th><th className="text-start font-medium">Remark</th><th className="font-medium">Fail</th><th /></tr></thead>
        <tbody>
          {bands.map((b, i) => (
            <tr key={i}>
              <td className="py-1 pe-1"><Input className="h-8 w-16" maxLength={5} aria-label="Grade" value={b.grade} onChange={(e) => upd(i, "grade", e.target.value)} /></td>
              <td className="pe-1"><Input className="h-8 w-20" type="number" min="0" max="100" aria-label="From percent" value={b.min_percent} onChange={(e) => upd(i, "min_percent", e.target.value)} /></td>
              <td className="pe-1"><Input className="h-8 w-20" type="number" min="0" max="5" step="0.1" aria-label="GPA" value={b.gpa ?? ""} onChange={(e) => upd(i, "gpa", e.target.value)} /></td>
              <td className="pe-1"><Input className="h-8" maxLength={80} aria-label="Remark" value={b.remark ?? ""} onChange={(e) => upd(i, "remark", e.target.value)} /></td>
              <td className="text-center"><input type="checkbox" aria-label="Fail grade" checked={b.is_fail} onChange={(e) => upd(i, "is_fail", e.target.checked)} /></td>
              <td><Button size="icon-sm" variant="ghost" aria-label="Remove grade" disabled={bands.length < 2} onClick={() => setBands(bands.filter((_, j) => j !== i))}><Trash2 /></Button></td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="mt-2 flex items-center gap-3">
        <Button size="sm" variant="outline" onClick={() => setBands([...bands, { min_percent: "", grade: "", gpa: null, remark: "", is_fail: false }])}><Plus /> Add grade</Button>
        {err && <span className="text-xs text-danger">{err}</span>}
      </div>
    </Dialog>
  );
}

function Types() {
  const types = useExamTypes();
  const qc = useQueryClient();
  const [edit, setEdit] = useState<ExamTypeT | "new" | null>(null);
  return (
    <Card className="p-4">
      <div className="mb-2 flex items-center"><p className="text-sm text-muted">The six standard types are built in; add your own, such as a quiz or pre-board exam.</p>
        <Button className="ms-auto" onClick={() => setEdit("new")}><Plus /> New type</Button></div>
      <ul className="divide-y divide-border">
        {types.data?.map((t) => (
          <li key={t.id} className="flex items-center gap-2 py-2 text-sm">
            <span className="font-medium">{t.name}</span>{t.name_ur && <span dir="rtl" className="text-muted">{t.name_ur}</span>}
            {t.is_system && <Badge>built-in</Badge>}{!t.is_active && <Badge tone="warning">inactive</Badge>}
            <Button className="ms-auto" size="icon-sm" variant="ghost" aria-label={`Edit ${t.name}`} onClick={() => setEdit(t)}><Pencil /></Button>
          </li>
        ))}
      </ul>
      {edit && <TypeDialog t={edit === "new" ? null : edit} onClose={() => setEdit(null)} onSaved={() => qc.invalidateQueries({ queryKey: ["exam-types"] })} />}
    </Card>
  );
}

function TypeDialog({ t, onClose, onSaved }: { t: ExamTypeT | null; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState({ name: t?.name ?? "", name_ur: t?.name_ur ?? "", display_order: String(t?.display_order ?? 50), is_active: t?.is_active ?? true });
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={t ? `Edit ${t.name}` : "New exam type"}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={f.name.trim().length < 2} onClick={async () => {
        setBusy(true);
        try { await api(t ? `/exams/types/${t.id}` : "/exams/types", { method: t ? "PUT" : "POST", body: { ...f, name: f.name.trim(), name_ur: f.name_ur || null, display_order: Number(f.display_order) } });
          toast.success("Exam type saved"); onSaved(); onClose(); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Name" required><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="Name in Urdu"><Input dir="rtl" value={f.name_ur} onChange={(e) => setF({ ...f, name_ur: e.target.value })} /></Field>
        <Field label="Order in lists"><Input type="number" value={f.display_order} onChange={(e) => setF({ ...f, display_order: e.target.value })} /></Field>
        <label className="flex items-end gap-2 pb-2 text-sm"><input type="checkbox" checked={f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> Active</label>
      </div>
    </Dialog>
  );
}

const CARD_OPTIONS: [string, string][] = [
  ["show_photo", "Student photograph"], ["show_components", "Theory / practical / oral columns (when a paper has them)"],
  ["show_subject_position", "Position in each subject"], ["show_gpa", "GPA (when the grading scale has GPA)"],
  ["show_class_position", "Position in the whole class"], ["show_attendance", "Attendance"], ["show_grade_scale", "Grading key"],
];

function ReportCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["report-card-settings"], queryFn: () => api<Record<string, any>>("/exams/report-card-settings") });
  const [f, setF] = useState<Record<string, any> | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (q.data) setF(q.data); }, [q.data]);
  if (!f) return <Skeleton className="h-40" />;
  return (
    <Card className="max-w-2xl p-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Title on the card"><Input maxLength={60} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
        <Field label="Page layout"><Select value={f.orientation} onChange={(e) => setF({ ...f, orientation: e.target.value })}><option value="portrait">A4 portrait</option><option value="landscape">A4 landscape</option></Select></Field>
      </div>
      <p className="mb-1.5 mt-4 text-sm font-medium">Show on the card</p>
      <div className="grid gap-1.5 sm:grid-cols-2">
        {CARD_OPTIONS.map(([k, l]) => <label key={k} className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!f[k]} onChange={(e) => setF({ ...f, [k]: e.target.checked })} /> {l}</label>)}
      </div>
      <p className="mt-3 text-xs text-muted">Every card carries the school logo and letterhead, marks, totals, grade, section position, result, teacher and principal remarks, signature lines for class teacher, principal and parent, and a QR verification code. The principal's signature and stamp come from Settings → Branding.</p>
      <Button className="mt-4" loading={busy} disabled={f.title.trim().length < 2} onClick={async () => {
        setBusy(true);
        try { await api("/exams/report-card-settings", { method: "PUT", body: f }); toast.success("Report card layout saved"); qc.invalidateQueries({ queryKey: ["report-card-settings"] }); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save layout</Button>
    </Card>
  );
}
