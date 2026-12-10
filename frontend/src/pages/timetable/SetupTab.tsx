import { useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Pencil, Plus, Trash2, Wand2 } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, CardHeader, CardTitle, Field, Input, Select, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";
import { useRooms, useTimetableSettings, WEEKDAYS, type BellT, type RoomT } from "@/lib/staff";
import { cn } from "@/lib/utils";

type Slot = { id: number | null; label: string; kind: BellT["kind"]; start_time: string; end_time: string };
const mins = (t: string) => { const [h, m] = t.split(":").map(Number); return h * 60 + m; };

export function SetupTab() {
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
      <BellEditor />
      <div className="grid content-start gap-4">
        <WorkingDays />
        <Rooms />
      </div>
    </div>
  );
}

function BellEditor() {
  const qc = useQueryClient();
  const s = useTimetableSettings();
  const [rows, setRows] = useState<Slot[]>([]);
  const [busy, setBusy] = useState(false);
  const [gen, setGen] = useState(false);
  useEffect(() => { if (s.data) setRows(s.data.bell.map((b) => ({ ...b }))); }, [s.data]);
  if (!s.data) return <Skeleton className="h-80" />;
  const problems = rows.map((r, i) => {
    if (!/^\d{2}:\d{2}$/.test(r.start_time) || !/^\d{2}:\d{2}$/.test(r.end_time)) return "Enter both times";
    if (mins(r.end_time) <= mins(r.start_time)) return "Ends before it starts";
    if (i > 0 && mins(r.start_time) < mins(rows[i - 1].end_time)) return "Overlaps the slot above";
    if (!r.label.trim()) return "Needs a name";
    return null;
  });
  const set = (i: number, patch: Partial<Slot>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const move = (i: number, d: -1 | 1) => { const n = [...rows]; [n[i], n[i + d]] = [n[i + d], n[i]]; setRows(n); };
  const add = () => {
    const last = rows[rows.length - 1];
    const start = last ? last.end_time : "08:00";
    const end = `${String(Math.floor((mins(start) + 35) / 60) % 24).padStart(2, "0")}:${String((mins(start) + 35) % 60).padStart(2, "0")}`;
    setRows([...rows, { id: null, label: `Period ${rows.filter((r) => r.kind === "period").length + 1}`, kind: "period", start_time: start, end_time: end }]);
  };
  const save = async () => {
    setBusy(true);
    try { await api("/timetable/bell", { method: "PUT", body: rows.map((r) => ({ ...r, label: r.label.trim() })) }); toast.success("Bell schedule saved"); qc.invalidateQueries({ queryKey: ["tt-settings"] }); qc.invalidateQueries({ queryKey: ["tt-overview"] }); qc.invalidateQueries({ queryKey: ["tt-grid"] }); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const dirty = JSON.stringify(rows) !== JSON.stringify(s.data.bell.map((b) => ({ ...b })));
  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle>Bell schedule</CardTitle>
        <Button size="sm" variant="outline" onClick={() => setGen(true)}><Wand2 /> Work it out</Button>
      </CardHeader>
      <CardContent>
        <p className="mb-3 text-xs text-muted">Assembly, periods and breaks for every working day. School opens at {rows[0]?.start_time ?? "—"} and closes at {rows[rows.length - 1]?.end_time ?? "—"}.</p>
        <div className="grid gap-2">
          {rows.map((r, i) => (
            <div key={i} className={cn("grid grid-cols-[1fr_7rem_6rem_6rem_auto] items-center gap-2", r.kind !== "period" && "opacity-90")}>
              <Input value={r.label} maxLength={30} onChange={(e) => set(i, { label: e.target.value })} aria-label="Name" className={problems[i] ? "border-danger" : ""} />
              <Select value={r.kind} onChange={(e) => set(i, { kind: e.target.value as Slot["kind"] })} aria-label="Type"><option value="period">Period</option><option value="break">Break</option><option value="assembly">Assembly</option></Select>
              <Input type="time" value={r.start_time} onChange={(e) => set(i, { start_time: e.target.value })} aria-label="Starts" />
              <Input type="time" value={r.end_time} onChange={(e) => set(i, { end_time: e.target.value })} aria-label="Ends" />
              <div className="flex">
                <Button size="icon-sm" variant="ghost" disabled={i === 0} onClick={() => move(i, -1)} aria-label="Move up"><ArrowUp /></Button>
                <Button size="icon-sm" variant="ghost" disabled={i === rows.length - 1} onClick={() => move(i, 1)} aria-label="Move down"><ArrowDown /></Button>
                <Button size="icon-sm" variant="ghost" onClick={() => setRows(rows.filter((_, j) => j !== i))} aria-label="Remove"><Trash2 className="text-danger" /></Button>
              </div>
              {problems[i] && <p className="col-span-5 -mt-1 text-xs text-danger">{problems[i]}</p>}
            </div>
          ))}
        </div>
        <div className="mt-3 flex items-center justify-between">
          <Button size="sm" variant="ghost" onClick={add}><Plus /> Add slot</Button>
          <div className="flex gap-2">
            {dirty && <Button variant="ghost" onClick={() => setRows(s.data!.bell.map((b) => ({ ...b })))}>Undo changes</Button>}
            <Button loading={busy} disabled={!dirty || problems.some(Boolean) || !rows.some((r) => r.kind === "period")} onClick={save}>Save schedule</Button>
          </div>
        </div>
        <p className="mt-2 text-xs text-muted">A slot that already has lessons cannot be removed or turned into a break; clear those lessons first.</p>
      </CardContent>
      {gen && <GenerateBell current={rows} onClose={() => setGen(false)} onApply={(r) => setRows(r)} />}
    </Card>
  );
}

function GenerateBell({ current, onClose, onApply }: { current: Slot[]; onClose: () => void; onApply: (r: Slot[]) => void }) {
  const [f, setF] = useState({ start: current[0]?.start_time ?? "08:00", assembly_minutes: 15, period_minutes: 35, periods: current.filter((r) => r.kind === "period").length || 8, break_after: 4, break_minutes: 30 });
  const [busy, setBusy] = useState(false);
  const n = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: k === "start" ? e.target.value : Number(e.target.value) });
  const go = async () => {
    setBusy(true);
    try {
      const rows = await api<Omit<Slot, "id">[]>("/timetable/bell/preview", { body: f });
      // keep existing slot ids in order of type so lessons stay attached to their periods
      const pool = { period: current.filter((r) => r.kind === "period" && r.id), break: current.filter((r) => r.kind === "break" && r.id), assembly: current.filter((r) => r.kind === "assembly" && r.id) };
      onApply(rows.map((r) => ({ ...r, id: pool[r.kind].shift()?.id ?? null })));
      toast.message("Schedule filled in below. Review it, then save.");
      onClose();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={onClose} title="Work out the bell schedule" size="sm" footer={<Button loading={busy} onClick={go}>Fill in</Button>}>
      <div className="grid grid-cols-2 gap-3">
        <Field label="School opens"><Input type="time" value={f.start} onChange={n("start")} /></Field>
        <Field label="Assembly (minutes)" hint="0 = none"><Input type="number" min={0} max={60} value={f.assembly_minutes} onChange={n("assembly_minutes")} /></Field>
        <Field label="Periods a day"><Input type="number" min={1} max={12} value={f.periods} onChange={n("periods")} /></Field>
        <Field label="Period length (minutes)"><Input type="number" min={20} max={90} value={f.period_minutes} onChange={n("period_minutes")} /></Field>
        <Field label="Break after period"><Input type="number" min={0} max={12} value={f.break_after} onChange={n("break_after")} /></Field>
        <Field label="Break (minutes)"><Input type="number" min={0} max={90} value={f.break_minutes} onChange={n("break_minutes")} /></Field>
      </div>
    </Dialog>
  );
}

function WorkingDays() {
  const qc = useQueryClient();
  const s = useTimetableSettings();
  const [days, setDays] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (s.data) setDays(s.data.working_days); }, [s.data]);
  const save = async () => {
    setBusy(true);
    try { await api("/timetable/working-days", { method: "PUT", body: { working_days: days } }); toast.success("Working days saved"); qc.invalidateQueries({ queryKey: ["tt-settings"] }); qc.invalidateQueries({ queryKey: ["tt-overview"] }); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Card>
      <CardHeader><CardTitle>Working days</CardTitle></CardHeader>
      <CardContent>
        <div className="flex flex-wrap gap-2">
          {WEEKDAYS.map((d, i) => (
            <label key={d} className={cn("flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-sm", days.includes(i) ? "border-primary bg-primary-soft text-primary" : "border-border")}>
              <input type="checkbox" className="sr-only" checked={days.includes(i)} onChange={(e) => setDays(e.target.checked ? [...days, i].sort() : days.filter((x) => x !== i))} />{d.slice(0, 3)}
            </label>
          ))}
        </div>
        <p className="mt-2 text-xs text-muted">Also used to count leave days and build monitoring sheets. Holidays come from the school calendar.</p>
        <div className="mt-3 flex justify-end"><Button size="sm" loading={busy} disabled={!days.length || JSON.stringify(days) === JSON.stringify(s.data?.working_days)} onClick={save}>Save</Button></div>
      </CardContent>
    </Card>
  );
}

const ROOM_KINDS: [string, string][] = [["classroom", "Classroom"], ["lab", "Laboratory"], ["library", "Library"], ["hall", "Hall"], ["ground", "Ground"], ["other", "Other"]];
function Rooms() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const rooms = useRooms();
  const [edit, setEdit] = useState<Partial<RoomT> | null>(null);
  const [del, setDel] = useState<RoomT | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["rooms"] });
  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle>Rooms</CardTitle>
        <Button size="sm" variant="outline" onClick={() => setEdit({ name: "", kind: "classroom", capacity: 40, is_active: true })}><Plus /> Add room</Button>
      </CardHeader>
      <CardContent>
        <p className="mb-2 text-xs text-muted">A class's room (set under Classes) is used for its lessons when a room with the same name exists. Labs can be given to subjects in the allocation.</p>
        <DataTable rows={rooms.data} loading={rooms.isLoading} rowKey={(r) => r.id} dense pageSize={10} empty="No rooms yet"
          columns={[
            { key: "n", header: "Room", cell: (r) => <>{r.name}{!r.is_active && <Badge className="ml-1">Inactive</Badge>}</>, sortValue: (r) => r.name },
            { key: "k", header: "Type", cell: (r) => ROOM_KINDS.find(([k]) => k === r.kind)?.[1] ?? r.kind },
            { key: "c", header: "Seats", align: "right", cell: (r) => <span className="num">{r.capacity}</span> },
            { key: "a", header: "", align: "right", cell: (r) => (
              <div className="flex justify-end">
                <Button size="icon-sm" variant="ghost" aria-label={`Edit ${r.name}`} onClick={() => setEdit(r)}><Pencil /></Button>
                {can("timetable.delete") && <Button size="icon-sm" variant="ghost" aria-label={`Delete ${r.name}`} onClick={() => setDel(r)}><Trash2 className="text-danger" /></Button>}
              </div>) },
          ]} />
      </CardContent>
      {edit && <RoomDialog value={edit} onClose={() => setEdit(null)} onDone={refresh} />}
      <ConfirmDialog open={!!del} onOpenChange={(o) => !o && setDel(null)} danger title="Delete room" confirmLabel="Delete"
        message={del && `Delete ${del.name}? A room used in the timetable cannot be deleted; mark it inactive instead.`}
        onConfirm={async () => {
          try { await api(`/timetable/rooms/${del!.id}`, { method: "DELETE" }); toast.success("Room deleted"); refresh(); }
          catch (e) { toast.error(errMsg(e)); throw e; }
        }} />
    </Card>
  );
}

function RoomDialog({ value, onClose, onDone }: { value: Partial<RoomT>; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState(value);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try { await api(value.id ? `/timetable/rooms/${value.id}` : "/timetable/rooms", { method: value.id ? "PUT" : "POST", body: { ...f, capacity: Number(f.capacity) } }); toast.success("Saved"); onDone(); onClose(); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={onClose} title={value.id ? `Edit ${value.name}` : "Add room"} size="sm" footer={<Button loading={busy} disabled={!f.name?.trim()} onClick={save}>Save</Button>}>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Name" required className="col-span-2"><Input value={f.name} maxLength={30} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="Type"><Select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>{ROOM_KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
        <Field label="Seats"><Input type="number" min={1} max={500} value={f.capacity} onChange={(e) => setF({ ...f, capacity: Number(e.target.value) })} /></Field>
        <label className="col-span-2 flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={!!f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> In use</label>
      </div>
    </Dialog>
  );
}
