import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Select } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { errMsg } from "@/lib/hooks";
import { useEmployees, useRooms, WEEKDAYS, type BellT, type EntryT } from "@/lib/staff";

type Alloc = { section: { label: string }; items: { subject_id: number; employee_id: number | null; room_id: number | null }[]; class_subjects: { id: number; name: string }[] };

/** Place or change one lesson by hand. The server refuses (409) a teacher or room that is busy then. */
export function CellDialog({ sectionId, weekday, slot, entry, onClose, onDone }: {
  sectionId: number; weekday: number; slot: BellT; entry?: EntryT; onClose: () => void; onDone: () => void;
}) {
  const alloc = useQuery({ queryKey: ["tt-alloc", sectionId], queryFn: () => api<Alloc>(`/timetable/allocations?section_id=${sectionId}`) });
  const emps = useEmployees();
  const rooms = useRooms();
  const [f, setF] = useState({ subject_id: String(entry?.subject_id ?? ""), employee_id: String(entry?.employee_id ?? ""), room_id: String(entry?.room_id ?? ""), locked: entry?.locked ?? true });
  const [busy, setBusy] = useState(false);
  const [clash, setClash] = useState<string | null>(null);
  const pickSubject = (sid: string) => {
    const a = alloc.data?.items.find((x) => String(x.subject_id) === sid);
    setF({ ...f, subject_id: sid, employee_id: a?.employee_id ? String(a.employee_id) : f.employee_id, room_id: a?.room_id ? String(a.room_id) : f.room_id });
    setClash(null);
  };
  const save = async () => {
    setBusy(true);
    setClash(null);
    try {
      await api("/timetable/cell", { method: "PUT", body: { section_id: sectionId, weekday, period_id: slot.id, subject_id: Number(f.subject_id),
        employee_id: f.employee_id ? Number(f.employee_id) : null, room_id: f.room_id ? Number(f.room_id) : null, locked: f.locked } });
      toast.success("Period saved"); onDone(); onClose();
    } catch (e) {
      if ((e as any)?.status === 409) setClash(errMsg(e)); else toast.error(errMsg(e));
    } finally { setBusy(false); }
  };
  const remove = async () => {
    setBusy(true);
    try { await api(`/timetable/entries/${entry!.id}`, { method: "DELETE" }); toast.success("Period cleared"); onDone(); onClose(); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={onClose} title={`${alloc.data?.section.label ?? ""} · ${WEEKDAYS[weekday]} · ${slot.label}`} description={`${slot.start_time}–${slot.end_time}`} size="sm"
      footer={<>
        {entry && <Button variant="ghost" className="mr-auto text-danger" disabled={busy} onClick={remove}>Clear period</Button>}
        <Button loading={busy} disabled={!f.subject_id} onClick={save}>Save</Button>
      </>}>
      <div className="grid gap-3">
        <Field label="Subject" required>
          <Select value={f.subject_id} onChange={(e) => pickSubject(e.target.value)}>
            <option value="">Choose…</option>
            {alloc.data?.class_subjects.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </Select>
        </Field>
        <Field label="Teacher">
          <Select value={f.employee_id} onChange={(e) => { setF({ ...f, employee_id: e.target.value }); setClash(null); }}>
            <option value="">No teacher yet</option>
            {emps.data?.filter((e) => e.employee_type === "teaching").map((e) => <option key={e.id} value={e.id}>{e.full_name}</option>)}
          </Select>
        </Field>
        <Field label="Room">
          <Select value={f.room_id} onChange={(e) => { setF({ ...f, room_id: e.target.value }); setClash(null); }}>
            <option value="">Not set</option>
            {rooms.data?.filter((r) => r.is_active).map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
          </Select>
        </Field>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={f.locked} onChange={(e) => setF({ ...f, locked: e.target.checked })} /> Lock (keep when the timetable is generated again)</label>
        {clash && <p role="alert" className="rounded-lg bg-red-500/10 px-3 py-2 text-sm text-red-700 dark:text-red-400">{clash}</p>}
      </div>
    </Dialog>
  );
}
