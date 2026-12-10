import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, GraduationCap, Pencil, Plus, Trash2, Users } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, CardHeader, CardTitle, Field, Input, PageHeader, Select, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg, useClasses, useSectionOptions, useSessions, type ClassT, type SectionT } from "@/lib/hooks";

type Subject = { id: number; name: string; code: string; name_ur: string | null; is_active: boolean };
type Emp = { id: number; full_name: string; designation: string };

export default function ClassesPage() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const { data: classes, isLoading } = useClasses();
  const subjects = useQuery({ queryKey: ["subjects"], queryFn: () => api<Subject[]>("/subjects") });
  const teachers = useQuery({ queryKey: ["teachers"], queryFn: () => api<{ items: Emp[] }>("/employees?employee_type=teaching&page_size=200"), enabled: can("employees.view") });
  const [classDlg, setClassDlg] = useState<Partial<ClassT> | null>(null);
  const [sectionDlg, setSectionDlg] = useState<{ classId: number; section?: SectionT } | null>(null);
  const [subjDlg, setSubjDlg] = useState<ClassT | null>(null);
  const [newSubject, setNewSubject] = useState(false);
  const [promoteOpen, setPromoteOpen] = useState(false);
  const [del, setDel] = useState<ClassT | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["classes"] });
  const subjName = new Map(subjects.data?.map((s) => [s.id, s.name]));

  return (
    <>
      <PageHeader title="Classes & sections" subtitle="Strength shown for the current academic session"
        actions={<>
          {can("students.approve") && <Button variant="outline" onClick={() => setPromoteOpen(true)}><GraduationCap /> Promote students</Button>}
          {can("subjects.create") && <Button variant="outline" onClick={() => setNewSubject(true)}><BookOpen /> New subject</Button>}
          {can("classes.create") && <Button onClick={() => setClassDlg({ display_order: (classes?.length ?? 0) })}><Plus /> New class</Button>}
        </>} />
      {isLoading ? <Skeleton className="h-64" /> : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {classes?.map((c) => {
            const strength = c.sections.reduce((a, s) => a + s.student_count, 0);
            const cap = c.sections.reduce((a, s) => a + s.capacity, 0);
            return (
              <Card key={c.id}>
                <CardHeader>
                  <div>
                    <CardTitle className="text-base">{c.name} {c.name_ur && <span className="font-urdu text-muted">· {c.name_ur}</span>}</CardTitle>
                    <p className="num text-xs text-muted">{strength} / {cap} students</p>
                  </div>
                  <div className="flex gap-1">
                    {can("classes.edit") && <Button variant="ghost" size="icon-sm" onClick={() => setClassDlg(c)} aria-label="Edit class"><Pencil /></Button>}
                    {can("classes.delete") && <Button variant="ghost" size="icon-sm" onClick={() => setDel(c)} aria-label="Delete class"><Trash2 /></Button>}
                  </div>
                </CardHeader>
                <CardContent className="space-y-3">
                  <ul className="space-y-1.5">
                    {c.sections.map((s) => (
                      <li key={s.id} className="flex items-center justify-between rounded-lg border border-border px-3 py-2 text-sm">
                        <div>
                          <span className="font-medium">Section {s.name}</span>{s.room && <span className="text-xs text-muted"> · {s.room}</span>}
                          <p className="text-xs text-muted">{s.class_teacher_name ?? "No class teacher"}</p>
                        </div>
                        <div className="flex items-center gap-2">
                          <Badge tone={s.student_count >= s.capacity ? "danger" : "neutral"}><Users className="size-3" /> {s.student_count}/{s.capacity}</Badge>
                          {can("classes.edit") && <Button variant="ghost" size="icon-sm" onClick={() => setSectionDlg({ classId: c.id, section: s })} aria-label="Edit section"><Pencil /></Button>}
                        </div>
                      </li>
                    ))}
                  </ul>
                  <div className="flex flex-wrap gap-1">
                    {c.subject_ids.map((id) => <Badge key={id} tone="primary">{subjName.get(id)}</Badge>)}
                    {c.subject_ids.length === 0 && <span className="text-xs text-muted">No subjects assigned</span>}
                  </div>
                  <div className="flex gap-2">
                    {can("classes.create") && <Button size="sm" variant="outline" onClick={() => setSectionDlg({ classId: c.id })}><Plus /> Section</Button>}
                    {can("classes.edit") && <Button size="sm" variant="outline" onClick={() => setSubjDlg(c)}><BookOpen /> Subjects</Button>}
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}

      {classDlg && <ClassDialog value={classDlg} onClose={() => setClassDlg(null)} onDone={refresh} />}
      {sectionDlg && <SectionDialog {...sectionDlg} teachers={teachers.data?.items ?? []} onClose={() => setSectionDlg(null)} onDone={refresh} />}
      {subjDlg && <SubjectsDialog cls={subjDlg} subjects={subjects.data ?? []} onClose={() => setSubjDlg(null)} onDone={refresh} />}
      {newSubject && <NewSubjectDialog onClose={() => setNewSubject(false)} onDone={() => qc.invalidateQueries({ queryKey: ["subjects"] })} />}
      {promoteOpen && <PromoteDialog onClose={() => setPromoteOpen(false)} onDone={refresh} />}
      <ConfirmDialog open={!!del} onOpenChange={(o) => !o && setDel(null)} danger title={`Delete ${del?.name}?`} confirmLabel="Delete"
        message="Classes with student history are deactivated instead of deleted, so past records stay intact."
        onConfirm={async () => { try { await api(`/classes/${del!.id}`, { method: "DELETE" }); toast.success("Done"); refresh(); } catch (e) { toast.error(errMsg(e)); } }} />
    </>
  );
}

function ClassDialog({ value, onClose, onDone }: { value: Partial<ClassT>; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ name: value.name ?? "", name_ur: value.name_ur ?? "", display_order: value.display_order ?? 0, is_active: value.is_active ?? true });
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open onOpenChange={onClose} title={value.id ? "Edit class" : "New class"} size="sm"
      footer={<Button loading={busy} disabled={!f.name.trim()} onClick={async () => {
        setBusy(true);
        try { await api(value.id ? `/classes/${value.id}` : "/classes", { method: value.id ? "PUT" : "POST", body: { ...f, name_ur: f.name_ur || null } }); toast.success("Saved"); onDone(); onClose(); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button>}>
      <div className="grid gap-3">
        <Field label="Name" required><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="e.g. Class 6" /></Field>
        <Field label="Name (Urdu)"><Input dir="rtl" value={f.name_ur} onChange={(e) => setF({ ...f, name_ur: e.target.value })} /></Field>
        <Field label="Display order"><Input type="number" value={f.display_order} onChange={(e) => setF({ ...f, display_order: Number(e.target.value) })} /></Field>
      </div>
    </Dialog>
  );
}

function SectionDialog({ classId, section, teachers, onClose, onDone }: { classId: number; section?: SectionT; teachers: Emp[]; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ name: section?.name ?? "", capacity: section?.capacity ?? 40, room: section?.room ?? "", class_teacher_id: section?.class_teacher_id ? String(section.class_teacher_id) : "", is_active: section?.is_active ?? true });
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open onOpenChange={onClose} title={section ? `Edit section ${section.name}` : "New section"} size="sm"
      footer={<Button loading={busy} disabled={!f.name.trim()} onClick={async () => {
        setBusy(true);
        const body = { ...f, room: f.room || null, class_teacher_id: f.class_teacher_id ? Number(f.class_teacher_id) : null };
        try { await api(section ? `/sections/${section.id}` : `/classes/${classId}/sections`, { method: section ? "PUT" : "POST", body }); toast.success("Saved"); onDone(); onClose(); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button>}>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Section name" required><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="A" /></Field>
        <Field label="Capacity" required><Input type="number" min={1} value={f.capacity} onChange={(e) => setF({ ...f, capacity: Number(e.target.value) })} /></Field>
        <Field label="Room"><Input value={f.room} onChange={(e) => setF({ ...f, room: e.target.value })} /></Field>
        <Field label="Class teacher"><Select value={f.class_teacher_id} onChange={(e) => setF({ ...f, class_teacher_id: e.target.value })}>
          <option value="">None</option>{teachers.map((t) => <option key={t.id} value={t.id}>{t.full_name}</option>)}
        </Select></Field>
      </div>
    </Dialog>
  );
}

function SubjectsDialog({ cls, subjects, onClose, onDone }: { cls: ClassT; subjects: Subject[]; onClose: () => void; onDone: () => void }) {
  const [sel, setSel] = useState(new Set(cls.subject_ids));
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open onOpenChange={onClose} title={`Subjects for ${cls.name}`} size="sm"
      footer={<Button loading={busy} onClick={async () => {
        setBusy(true);
        try { await api(`/classes/${cls.id}/subjects`, { method: "PUT", body: { subject_ids: [...sel] } }); toast.success("Saved"); onDone(); onClose(); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button>}>
      <div className="grid grid-cols-2 gap-2">
        {subjects.map((s) => (
          <label key={s.id} className="flex items-center gap-2 rounded-lg border border-border px-3 py-2 text-sm">
            <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={sel.has(s.id)}
              onChange={(e) => { const n = new Set(sel); e.target.checked ? n.add(s.id) : n.delete(s.id); setSel(n); }} />
            {s.name}
          </label>
        ))}
        {subjects.length === 0 && <p className="col-span-2 text-sm text-muted">Create subjects first.</p>}
      </div>
    </Dialog>
  );
}

function NewSubjectDialog({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ name: "", code: "", name_ur: "" });
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open onOpenChange={onClose} title="New subject" size="sm"
      footer={<Button loading={busy} disabled={!f.name || !f.code} onClick={async () => {
        setBusy(true);
        try { await api("/subjects", { body: { ...f, name_ur: f.name_ur || null } }); toast.success("Subject created"); onDone(); onClose(); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Create</Button>}>
      <div className="grid gap-3">
        <Field label="Name" required><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="Code" required><Input value={f.code} onChange={(e) => setF({ ...f, code: e.target.value.toUpperCase() })} placeholder="MATH" /></Field>
        <Field label="Name (Urdu)"><Input dir="rtl" value={f.name_ur} onChange={(e) => setF({ ...f, name_ur: e.target.value })} /></Field>
      </div>
    </Dialog>
  );
}

function PromoteDialog({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const { options } = useSectionOptions();
  const sessions = useSessions();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [toSession, setToSession] = useState("");
  const [keepRoll, setKeepRoll] = useState(true);
  const [excluded, setExcluded] = useState(new Set<number>());
  const [busy, setBusy] = useState(false);
  const roster = useQuery({
    queryKey: ["students", "promote", from],
    queryFn: () => api<{ items: { id: number; full_name: string; roll_no: number | null }[] }>(`/students?section_id=${from}&page_size=200&sort=roll_no`),
    enabled: !!from,
  });
  const ids = (roster.data?.items ?? []).filter((s) => !excluded.has(s.id)).map((s) => s.id);
  return (
    <Dialog open onOpenChange={onClose} title="Promote students" size="lg"
      description="Students move into the chosen section of the target session; their current placement is closed as 'promoted'. Untick anyone who is detained."
      footer={<Button loading={busy} disabled={!from || !to || !toSession || ids.length === 0} onClick={async () => {
        setBusy(true);
        try {
          const r = await api<any>("/students/promote", { body: { student_ids: ids, to_session_id: Number(toSession), to_section_id: Number(to), keep_roll_numbers: keepRoll } });
          toast.success(`Promoted ${r.promoted} students${r.skipped.length ? `, skipped ${r.skipped.length}` : ""}`); onDone(); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Promote {ids.length} students</Button>}>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="From section"><Select value={from} onChange={(e) => { setFrom(e.target.value); setExcluded(new Set()); }}>
          <option value="">Select…</option>{options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</Select></Field>
        <Field label="Target session"><Select value={toSession} onChange={(e) => setToSession(e.target.value)}>
          <option value="">Select…</option>{sessions.data?.map((s) => <option key={s.id} value={s.id}>{s.name}{s.is_current ? " (current)" : ""}</option>)}</Select></Field>
        <Field label="To section"><Select value={to} onChange={(e) => setTo(e.target.value)}>
          <option value="">Select…</option>{options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</Select></Field>
      </div>
      <label className="mt-3 flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={keepRoll} onChange={(e) => setKeepRoll(e.target.checked)} /> Keep roll numbers where free</label>
      {sessions.data && sessions.data.length < 2 && <p className="mt-2 text-xs text-warning">Create the next academic session in Settings first.</p>}
      <div className="mt-3 grid max-h-64 grid-cols-2 gap-1 overflow-y-auto sm:grid-cols-3">
        {roster.data?.items.map((s) => (
          <label key={s.id} className="flex items-center gap-2 rounded px-2 py-1 text-sm hover:bg-surface-2">
            <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={!excluded.has(s.id)}
              onChange={(e) => { const n = new Set(excluded); e.target.checked ? n.delete(s.id) : n.add(s.id); setExcluded(n); }} />
            <span className="num text-xs text-muted">{s.roll_no}</span> {s.full_name}
          </label>
        ))}
      </div>
    </Dialog>
  );
}
