import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent, Empty, Input, Select, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg, useSectionOptions } from "@/lib/hooks";
import { addDays, CATEGORIES, WEEKDAY_SHORT } from "@/lib/staff";
import { cn, fmtDate, isoToday } from "@/lib/utils";

type Grid = { section: string; category_label: string; dates: string[]; rows: { student_id: number; roll_no: number | null; name: string; marks: Record<string, { rating: string; remark: string | null }> }[] };
const RATINGS: [string, string, string][] = [["good", "Good", "G"], ["fair", "Fair", "F"], ["poor", "Poor", "P"], ["absent", "Absent", "A"]];
const TONE: Record<string, string> = { good: "border-green-600 bg-green-500/15 text-green-700 dark:text-green-400", fair: "border-amber-500 bg-amber-500/15 text-amber-700 dark:text-amber-400", poor: "border-red-500 bg-red-500/15 text-red-700 dark:text-red-400", absent: "border-border bg-surface-2 text-muted" };

/** Record one day's check (notebooks, homework, uniform, …) for a class; the past week is shown alongside. */
export function ObservationsTab() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const sections = useSectionOptions();
  const [section, setSection] = useState("");
  const [category, setCategory] = useState("notebook");
  const [day, setDay] = useState(isoToday());
  const [edits, setEdits] = useState<Record<number, { rating: string; remark: string }>>({});
  const [busy, setBusy] = useState(false);
  const canEdit = can("inspection.create") || can("homework.edit");
  const q = useQuery({
    queryKey: ["observations", section, category, day],
    queryFn: () => api<Grid>(`/inspection/observations?section_id=${section}&category=${category}&date_from=${addDays(day, -6)}&date_to=${day}`),
    enabled: !!section,
  });
  useEffect(() => setEdits({}), [section, category, day]);
  const rows = q.data?.rows ?? [];
  const past = (q.data?.dates ?? []).filter((d) => d !== day);
  const cur = (r: Grid["rows"][number]) => edits[r.student_id] ?? { rating: r.marks[day]?.rating ?? "", remark: r.marks[day]?.remark ?? "" };
  const set = (r: Grid["rows"][number], patch: Partial<{ rating: string; remark: string }>) => setEdits({ ...edits, [r.student_id]: { ...cur(r), ...patch } });
  const save = async () => {
    setBusy(true);
    try {
      const body = { section_id: Number(section), obs_date: day, category, rows: Object.entries(edits).map(([id, v]) => ({ student_id: Number(id), rating: v.rating || null, remark: v.remark.trim() || null })) };
      const r = await api<{ changed: number }>("/inspection/observations", { method: "PUT", body });
      toast.success(`${r.changed} change(s) saved`); setEdits({}); qc.invalidateQueries({ queryKey: ["observations"] });
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const future = day > isoToday();
  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Select className="w-52" value={section} onChange={(e) => setSection(e.target.value)} aria-label="Class"><option value="">Choose a class…</option>{sections.options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</Select>
        <Select className="w-48" value={category} onChange={(e) => setCategory(e.target.value)} aria-label="What is checked">{CATEGORIES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select>
        <Input type="date" className="w-44" max={isoToday()} value={day} onChange={(e) => setDay(e.target.value)} aria-label="Date" />
        {canEdit && section && rows.length > 0 && (
          <div className="ml-auto flex gap-2">
            <Button variant="outline" disabled={future} onClick={() => setEdits(Object.fromEntries(rows.map((r) => [r.student_id, { ...cur(r), rating: cur(r).rating || "good" }])))}>Mark the rest good</Button>
            <Button loading={busy} disabled={!Object.keys(edits).length || future} onClick={save}>Save</Button>
          </div>
        )}
      </div>
      {!section ? <Card><Empty title="Choose a class" hint="Record notebook, homework, uniform, discipline, cleanliness or progress checks for each student." /></Card>
        : q.isLoading || !q.data ? <Skeleton className="h-64" />
        : rows.length === 0 ? <Card><Empty title="No students on this class roll" /></Card>
        : (
          <Card><CardContent className="overflow-x-auto pt-4">
            <table className="w-full min-w-[760px] text-sm">
              <thead>
                <tr className="text-left text-xs text-muted">
                  <th className="w-12 py-1">Roll</th><th>Student</th>
                  {past.map((d) => <th key={d} className="w-10 text-center font-normal">{WEEKDAY_SHORT[(new Date(d + "T00:00:00").getDay() + 6) % 7]}<br />{d.slice(8)}</th>)}
                  <th className="w-64 text-center">{fmtDate(day)}</th><th>Remark</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const v = cur(r);
                  return (
                    <tr key={r.student_id} className="border-t border-border">
                      <td className="num py-1.5">{r.roll_no ?? "—"}</td>
                      <td>{r.name}</td>
                      {past.map((d) => {
                        const m = r.marks[d];
                        return <td key={d} className="text-center" title={m?.remark ?? undefined}>{m ? <span className={cn("inline-grid size-6 place-items-center rounded border text-[11px] font-semibold", TONE[m.rating])}>{RATINGS.find(([k]) => k === m.rating)?.[2]}</span> : <span className="text-muted">·</span>}</td>;
                      })}
                      <td>
                        <div className="flex justify-center gap-1" role="radiogroup" aria-label={`${r.name} on ${fmtDate(day)}`}>
                          {RATINGS.map(([k, l]) => (
                            <button key={k} type="button" role="radio" aria-checked={v.rating === k} disabled={!canEdit || future}
                              onClick={() => set(r, { rating: v.rating === k ? "" : k })}
                              className={cn("rounded-md border px-2 py-0.5 text-xs", v.rating === k ? TONE[k] : "border-border text-muted hover:bg-surface-2")}>{l}</button>
                          ))}
                        </div>
                      </td>
                      <td><Input value={v.remark} maxLength={200} disabled={!canEdit || future} placeholder="Optional" aria-label={`Remark for ${r.name}`} onChange={(e) => set(r, { remark: e.target.value })} /></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p className="mt-2 text-xs text-muted">The past week is shown for comparison (G good, F fair, P poor, A absent). Click a selected rating again to clear it.</p>
          </CardContent></Card>
        )}
    </div>
  );
}
