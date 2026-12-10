import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Card, Field, Input, PageHeader, Select, Textarea } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import { cn, isoToday, titleCase } from "@/lib/utils";

const TYPES = ["holiday", "national_holiday", "islamic", "exam", "ptm", "sports", "event", "meeting", "session", "custom"];
const TONE: Record<string, string> = {
  holiday: "bg-red-500/12 text-red-700 dark:text-red-300", national_holiday: "bg-red-500/12 text-red-700 dark:text-red-300",
  islamic: "bg-emerald-500/12 text-emerald-700 dark:text-emerald-300", exam: "bg-amber-500/15 text-amber-800 dark:text-amber-300",
  ptm: "bg-sky-500/12 text-sky-700 dark:text-sky-300", sports: "bg-violet-500/12 text-violet-700 dark:text-violet-300",
};
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

export default function CalendarPage() {
  const { can } = useAuth();
  const { t } = useI18n();
  const qc = useQueryClient();
  const [cursor, setCursor] = useState(() => { const d = new Date(); return new Date(d.getFullYear(), d.getMonth(), 1); });
  const [edit, setEdit] = useState<any>(null);
  const first = new Date(cursor);
  const gridStart = new Date(first); gridStart.setDate(1 - ((first.getDay() + 6) % 7)); // Monday first
  const cells = Array.from({ length: 42 }, (_, i) => { const d = new Date(gridStart); d.setDate(gridStart.getDate() + i); return d; });
  const start = iso(cells[0]), end = iso(cells[41]);
  const { data } = useQuery({ queryKey: ["calendar", start, end], queryFn: () => api<any[]>(`/calendar?start=${start}&end=${end}`) });
  const today = isoToday();
  const shift = (m: number) => setCursor(new Date(cursor.getFullYear(), cursor.getMonth() + m, 1));
  return (
    <>
      <PageHeader title={t("Calendar")} subtitle="Holidays, exams, meetings and school events. Islamic dates can be adjusted after moon sighting."
        actions={<>
          <Button variant="outline" size="icon" onClick={() => shift(-1)} aria-label="Previous month"><ChevronLeft className="rtl:rotate-180" /></Button>
          <span className="min-w-36 text-center font-medium">{cursor.toLocaleString("en", { month: "long", year: "numeric" })}</span>
          <Button variant="outline" size="icon" onClick={() => shift(1)} aria-label="Next month"><ChevronRight className="rtl:rotate-180" /></Button>
          {can("calendar.create") && <Button onClick={() => setEdit({ title: "", event_type: "event", start_date: today, end_date: today, is_holiday: false, is_tentative: false, description: "" })}><Plus /> Add event</Button>}
        </>} />
      <Card className="overflow-hidden">
        <div className="grid grid-cols-7 border-b border-border bg-surface-2/60 text-center text-xs text-muted">
          {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => <div key={d} className="py-2">{d}</div>)}
        </div>
        <div className="grid grid-cols-7">
          {cells.map((d) => {
            const ds = iso(d);
            const evs = (data ?? []).filter((e) => e.start_date <= ds && e.end_date >= ds);
            const out = d.getMonth() !== cursor.getMonth();
            return (
              <div key={ds} className={cn("min-h-24 border-b border-e border-border p-1.5", out && "bg-surface-2/40", d.getDay() === 0 && "bg-surface-2/60")}
                onDoubleClick={() => can("calendar.create") && setEdit({ title: "", event_type: "event", start_date: ds, end_date: ds, is_holiday: false, is_tentative: false, description: "" })}>
                <div className={cn("num mb-1 grid size-6 place-items-center rounded-full text-xs", ds === today ? "bg-primary text-primary-fg" : out ? "text-muted/60" : "text-muted")}>{d.getDate()}</div>
                <div className="space-y-0.5">
                  {evs.slice(0, 3).map((e) => (
                    <button key={e.id} onClick={() => can("calendar.edit") && setEdit(e)} title={e.title}
                      className={cn("block w-full truncate rounded px-1.5 py-0.5 text-start text-[11px]", TONE[e.event_type] ?? "bg-primary-soft text-primary")}>
                      {e.is_tentative && "~ "}{e.title}
                    </button>
                  ))}
                  {evs.length > 3 && <p className="px-1 text-[10px] text-muted">+{evs.length - 3} more</p>}
                </div>
              </div>
            );
          })}
        </div>
      </Card>
      <div className="mt-3 flex flex-wrap gap-2 text-xs"><Badge>~ = tentative (depends on moon sighting)</Badge><Badge>Double-click a day to add an event</Badge></div>
      {edit && <EventDialog value={edit} onClose={() => setEdit(null)} onDone={() => { qc.invalidateQueries({ queryKey: ["calendar"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); }} />}
    </>
  );
}

function EventDialog({ value, onClose, onDone }: { value: any; onClose: () => void; onDone: () => void }) {
  const { can } = useAuth();
  const [f, setF] = useState({ ...value, description: value.description ?? "" });
  const [busy, setBusy] = useState(false);
  const body = { title: f.title, title_ur: f.title_ur || null, event_type: f.event_type, start_date: f.start_date, end_date: f.end_date, is_holiday: f.is_holiday, is_tentative: f.is_tentative, description: f.description || null };
  return (
    <Dialog open onOpenChange={onClose} title={value.id ? "Edit event" : "New event"}
      footer={<>
        {value.id && can("calendar.delete") && <Button variant="ghost" className="me-auto text-danger" onClick={async () => {
          try { await api(`/calendar/${value.id}`, { method: "DELETE" }); toast.success("Deleted"); onDone(); onClose(); } catch (e) { toast.error(errMsg(e)); }
        }}><Trash2 /> Delete</Button>}
        <Button loading={busy} disabled={!f.title || !f.start_date || !f.end_date} onClick={async () => {
          setBusy(true);
          try { await api(value.id ? `/calendar/${value.id}` : "/calendar", { method: value.id ? "PUT" : "POST", body }); toast.success("Saved"); onDone(); onClose(); }
          catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
        }}>Save</Button>
      </>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Title" required className="sm:col-span-2"><Input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
        <Field label="Type"><Select value={f.event_type} onChange={(e) => setF({ ...f, event_type: e.target.value, is_holiday: ["holiday", "national_holiday"].includes(e.target.value) || f.is_holiday })}>{TYPES.map((x) => <option key={x} value={x}>{titleCase(x)}</option>)}</Select></Field>
        <div />
        <Field label="Starts"><Input type="date" value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value, end_date: f.end_date < e.target.value ? e.target.value : f.end_date })} /></Field>
        <Field label="Ends"><Input type="date" value={f.end_date} min={f.start_date} onChange={(e) => setF({ ...f, end_date: e.target.value })} /></Field>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={f.is_holiday} onChange={(e) => setF({ ...f, is_holiday: e.target.checked })} /> School closed (holiday)</label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={f.is_tentative} onChange={(e) => setF({ ...f, is_tentative: e.target.checked })} /> Tentative (moon sighting)</label>
        <Field label="Description" className="sm:col-span-2"><Textarea value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field>
      </div>
    </Dialog>
  );
}
