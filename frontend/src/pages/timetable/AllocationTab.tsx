import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Eraser, Sparkles, Wand2 } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, CardHeader, CardTitle, Input, Select, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { errMsg } from "@/lib/hooks";
import { useEmployees, useRooms } from "@/lib/staff";
import { cn } from "@/lib/utils";

type Overview = { periods_per_week: number; warnings: string[]; sections: { id: number; label: string; room: string | null; allocated: number; placed: number; without_teacher: number }[] };
type Row = { subject_id: number; subject: string; employee_id: string; room_id: string; periods_per_week: string; placed: number; on: boolean };
type GenResult = { placed: number; kept: number; unplaced: { section: string; subject: string; teacher: string | null; periods: number }[] };

export function AllocationTab() {
  const qc = useQueryClient();
  const ov = useQuery({ queryKey: ["tt-overview"], queryFn: () => api<Overview>("/timetable/overview") });
  const [sel, setSel] = useState<number | null>(null);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [result, setResult] = useState<GenResult | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<null | "generate" | "clear">(null);
  const [perDay, setPerDay] = useState("2");
  const refresh = () => { for (const k of [["tt-overview"], ["tt-grid"], ["tt-alloc"], ["tt-mine"]]) qc.invalidateQueries({ queryKey: k }); };
  const targets = picked.size ? [...picked] : [];
  const targetLabel = picked.size ? `${picked.size} selected class${picked.size === 1 ? "" : "es"}` : "all classes";
  const suggest = async () => {
    setBusy("suggest");
    try { const r = await api<{ added: number }>("/timetable/allocations/suggest", { body: { section_ids: targets } }); toast.success(r.added ? `${r.added} subject allocation(s) added from class subjects and teacher assignments` : "Nothing missing: every class subject already has an allocation"); refresh(); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(null); }
  };
  const toggle = (id: number) => setPicked((p) => { const n = new Set(p); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
          <CardTitle>Classes</CardTitle>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="outline" loading={busy === "suggest"} onClick={suggest}><Sparkles /> Suggest allocations</Button>
            <Button size="sm" onClick={() => setConfirm("generate")}><Wand2 /> Generate</Button>
            <Button size="sm" variant="ghost" disabled={!picked.size} onClick={() => setConfirm("clear")}><Eraser /> Clear</Button>
          </div>
        </CardHeader>
        <CardContent>
          {ov.isLoading || !ov.data ? <Skeleton className="h-64" /> : (
            <>
              <p className="mb-2 text-xs text-muted">{ov.data.periods_per_week} teaching periods a week. Tick classes to generate or clear only those; otherwise all classes are used.</p>
              {ov.data.warnings.length > 0 && (
                <div role="alert" className="mb-3 rounded-lg bg-amber-500/10 p-3 text-sm text-amber-800 dark:text-amber-300">
                  {ov.data.warnings.map((w) => <p key={w} className="flex gap-2"><AlertTriangle className="mt-0.5 size-4 shrink-0" />{w}</p>)}
                </div>
              )}
              <table className="w-full text-sm">
                <thead><tr className="text-left text-xs text-muted"><th className="w-8 py-1" /><th>Class</th><th className="text-right">Allocated</th><th className="text-right">Placed</th><th className="text-right">No teacher</th></tr></thead>
                <tbody>
                  {ov.data.sections.map((s) => (
                    <tr key={s.id} className={cn("cursor-pointer border-t border-border hover:bg-surface-2", sel === s.id && "bg-primary-soft")} onClick={() => setSel(s.id)}>
                      <td className="py-1.5" onClick={(e) => e.stopPropagation()}><input type="checkbox" className="size-4 accent-[var(--primary)]" aria-label={`Select ${s.label}`} checked={picked.has(s.id)} onChange={() => toggle(s.id)} /></td>
                      <td className="py-1.5 font-medium">{s.label}</td>
                      <td className={cn("text-right num", s.allocated > ov.data.periods_per_week && "text-danger")}>{s.allocated || "—"}</td>
                      <td className={cn("text-right num", s.allocated && s.placed < s.allocated && "text-amber-700 dark:text-amber-400")}>{s.placed}</td>
                      <td className="text-right num">{s.without_teacher || ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
          {result && (
            <div className="mt-4 rounded-lg border border-border p-3 text-sm" role="status">
              <p><b className="num">{result.placed}</b> periods placed{result.kept ? `, ${result.kept} locked kept` : ""}.</p>
              {result.unplaced.length > 0 ? (
                <>
                  <p className="mt-1 text-amber-700 dark:text-amber-400">These could not be placed without a clash. Reduce periods, change the teacher, or place them by hand:</p>
                  <ul className="mt-1 list-disc pl-5">{result.unplaced.map((u, i) => <li key={i}>{u.section} · {u.subject}{u.teacher && ` (${u.teacher})`}: {u.periods}</li>)}</ul>
                </>
              ) : <p className="mt-1 text-green-700 dark:text-green-400">Every allocated period was placed with no clashes.</p>}
            </div>
          )}
        </CardContent>
      </Card>
      {sel ? <SectionAllocation sectionId={sel} perWeek={ov.data?.periods_per_week ?? 0} onSaved={refresh} /> : (
        <Card><CardContent className="py-12 text-center text-sm text-muted">Choose a class to set its subjects, teachers, rooms and periods per week.</CardContent></Card>
      )}
      <ConfirmDialog open={confirm === "generate"} onOpenChange={(o) => !o && setConfirm(null)} title={`Generate timetable for ${targetLabel}`} confirmLabel="Generate"
        message={<>
          <p>Unlocked periods of {targetLabel} are replaced. Periods placed by hand (locked) and other classes' timetables are kept and respected.</p>
          <label className="mt-3 flex items-center gap-2 text-text">Most periods of one subject in a day
            <Select className="w-20" value={perDay} onChange={(e) => setPerDay(e.target.value)}>{["1", "2", "3"].map((n) => <option key={n}>{n}</option>)}</Select>
          </label>
        </>}
        onConfirm={async () => {
          try { const r = await api<GenResult>("/timetable/generate", { body: { section_ids: targets, max_same_per_day: Number(perDay) } }); setResult(r); refresh(); toast.success(`Timetable generated: ${r.placed} periods placed`); }
          catch (e) { toast.error(errMsg(e)); throw e; }
        }} />
      <ConfirmDialog open={confirm === "clear"} onOpenChange={(o) => !o && setConfirm(null)} danger title={`Clear ${targetLabel}`} confirmLabel="Clear"
        message="Unlocked periods of the selected classes are removed. Locked periods stay."
        onConfirm={async () => {
          try { const r = await api<{ removed: number }>("/timetable/clear", { body: { section_ids: targets } }); toast.success(`${r.removed} period(s) cleared`); refresh(); }
          catch (e) { toast.error(errMsg(e)); throw e; }
        }} />
    </div>
  );
}

function SectionAllocation({ sectionId, perWeek, onSaved }: { sectionId: number; perWeek: number; onSaved: () => void }) {
  const emps = useEmployees();
  const rooms = useRooms();
  const q = useQuery({
    queryKey: ["tt-alloc", sectionId],
    queryFn: () => api<{ section: { label: string; room: string | null }; items: any[]; class_subjects: { id: number; name: string; code: string }[] }>(`/timetable/allocations?section_id=${sectionId}`),
  });
  const [rows, setRows] = useState<Row[]>([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!q.data) return;
    const have = new Map(q.data.items.map((a) => [a.subject_id, a]));
    const extra = q.data.items.filter((a) => !q.data!.class_subjects.some((s) => s.id === a.subject_id));
    setRows([...q.data.class_subjects.map((s) => ({ id: s.id, name: s.name })), ...extra.map((a) => ({ id: a.subject_id, name: a.subject }))].map((s) => {
      const a = have.get(s.id);
      return { subject_id: s.id, subject: s.name, on: !!a, employee_id: a?.employee_id ? String(a.employee_id) : "", room_id: a?.room_id ? String(a.room_id) : "", periods_per_week: a ? String(a.periods_per_week) : "", placed: a?.placed ?? 0 };
    }));
  }, [q.data]);
  if (q.isLoading || !q.data) return <Skeleton className="h-64" />;
  const total = rows.filter((r) => r.on).reduce((a, r) => a + (Number(r.periods_per_week) || 0), 0);
  const invalid = rows.some((r) => r.on && !(Number(r.periods_per_week) >= 1 && Number(r.periods_per_week) <= 48));
  const set = (i: number, patch: Partial<Row>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const save = async () => {
    setBusy(true);
    try {
      const r = await api<{ warning: string | null }>(`/timetable/allocations/${sectionId}`, { method: "PUT", body: rows.filter((x) => x.on).map((x) => ({
        subject_id: x.subject_id, employee_id: x.employee_id ? Number(x.employee_id) : null, room_id: x.room_id ? Number(x.room_id) : null, periods_per_week: Number(x.periods_per_week) })) });
      if (r.warning) toast.warning(r.warning); else toast.success("Allocation saved");
      onSaved();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle>{q.data.section.label}{q.data.section.room && <span className="ml-2 text-sm font-normal text-muted">Room {q.data.section.room}</span>}</CardTitle>
        <Badge tone={total > perWeek ? "danger" : "neutral"}><span className="num">{total} / {perWeek}</span> periods</Badge>
      </CardHeader>
      <CardContent>
        {rows.length === 0 ? <p className="text-sm text-muted">This class has no subjects. Add them under Classes first.</p> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[560px] text-sm">
              <thead><tr className="text-left text-xs text-muted"><th className="py-1">Subject</th><th>Teacher</th><th>Room</th><th className="text-right">Per week</th><th className="text-right">Placed</th></tr></thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={r.subject_id} className="border-t border-border">
                    <td className="py-1.5 pr-2">
                      <label className="flex items-center gap-2"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={r.on} onChange={(e) => set(i, { on: e.target.checked, periods_per_week: r.periods_per_week || "5" })} />{r.subject}</label>
                    </td>
                    <td className="pr-2"><Select disabled={!r.on} value={r.employee_id} onChange={(e) => set(i, { employee_id: e.target.value })} aria-label={`Teacher for ${r.subject}`}>
                      <option value="">No teacher yet</option>
                      {emps.data?.filter((e) => e.employee_type === "teaching").map((e) => <option key={e.id} value={e.id}>{e.full_name}</option>)}
                    </Select></td>
                    <td className="pr-2"><Select disabled={!r.on} value={r.room_id} onChange={(e) => set(i, { room_id: e.target.value })} aria-label={`Room for ${r.subject}`}>
                      <option value="">Not set</option>
                      {rooms.data?.filter((x) => x.is_active).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
                    </Select></td>
                    <td className="text-right"><Input disabled={!r.on} type="number" min={1} max={48} className="ml-auto w-20 text-right" value={r.periods_per_week} onChange={(e) => set(i, { periods_per_week: e.target.value })} aria-label={`Periods per week for ${r.subject}`} /></td>
                    <td className={cn("text-right num", r.on && r.placed < Number(r.periods_per_week) && "text-amber-700 dark:text-amber-400")}>{r.on ? r.placed : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="mt-3 flex items-center justify-end gap-3">
          {total > perWeek && <p className="text-sm text-danger" role="alert">More periods than the week has ({perWeek}).</p>}
          <Button loading={busy} disabled={invalid || rows.length === 0} onClick={save}>Save allocation</Button>
        </div>
      </CardContent>
    </Card>
  );
}
