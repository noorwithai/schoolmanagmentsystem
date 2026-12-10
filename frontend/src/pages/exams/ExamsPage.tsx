import { useQueryClient } from "@tanstack/react-query";
import { FileStack, Layers, NotebookPen, Plus, Settings2 } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Empty, Field, Input, PageHeader, Select, Textarea } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { STATUS, useExams, useExamTypes, useScales, type ExamT } from "@/lib/exams";
import { errMsg, useClasses, useSessions } from "@/lib/hooks";
import { fmtDate, isoToday } from "@/lib/utils";

export default function ExamsPage() {
  const { can, me } = useAuth();
  const nav = useNavigate();
  const sessions = useSessions();
  const [sessionId, setSessionId] = useState("");
  const exams = useExams(sessionId || undefined);
  const [creating, setCreating] = useState(false);
  const df = me?.school.date_format;
  return (
    <>
      <PageHeader title="Examinations" subtitle="Date sheets, marks entry, results and report cards"
        actions={<>
          <Select aria-label="Session" className="w-40" value={sessionId} onChange={(e) => setSessionId(e.target.value)}>
            <option value="">Current session</option>
            {sessions.data?.filter((s) => !s.is_current).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </Select>
          {can("exams.view") && <Button variant="outline" asChild><Link to="/exams/annual"><Layers /> Annual result</Link></Button>}
          {can("settings.edit") && <Button variant="outline" asChild><Link to="/exams/settings"><Settings2 /> Grading & templates</Link></Button>}
          {can("exams.create") && <Button onClick={() => setCreating(true)}><Plus /> New exam</Button>}
        </>} />
      <DataTable rows={exams.data ?? []} loading={exams.isLoading} rowKey={(r) => r.id} onRowClick={(r) => nav(`/exams/${r.id}`)}
        empty={<Empty icon={<NotebookPen />} title="No examinations in this session"
          hint={can("exams.create") ? "Create an exam, pick the classes, and a date sheet is prepared from each class's subjects." : "Exams appear here once the examination controller creates them."} />}
        columns={[
          { key: "n", header: "Exam", cell: (r: ExamT) => <div><p className="font-medium">{r.name}</p><p className="text-xs text-muted">{r.exam_type}</p></div>, sortValue: (r) => r.name },
          { key: "d", header: "Dates", cell: (r: ExamT) => <span className="num text-sm">{fmtDate(r.start_date, df)} – {fmtDate(r.end_date, df)}</span>, sortValue: (r) => r.start_date },
          { key: "c", header: "Classes", align: "right", cell: (r: ExamT) => <span className="num">{r.classes}</span> },
          { key: "p", header: "Papers", align: "right", cell: (r: ExamT) => <span className="num">{r.papers}</span> },
          { key: "r", header: "Result", align: "right", cell: (r: ExamT) => r.results ? <span className="num text-sm">{r.passed}/{r.results} passed</span> : <span className="text-muted">—</span> },
          { key: "s", header: "Status", cell: (r: ExamT) => <Badge tone={STATUS[r.status].tone}>{STATUS[r.status].label}</Badge>, sortValue: (r) => r.status },
        ]} />
      {can("documents.view") && (
        <p className="mt-4 text-sm text-muted"><FileStack className="mr-1 inline size-4" />Certificates, ID cards and other documents are under <Link className="text-primary underline-offset-2 hover:underline" to="/documents">Documents</Link>.</p>
      )}
      {creating && <CreateExamDialog onClose={() => setCreating(false)} onCreated={(id) => nav(`/exams/${id}`)} />}
    </>
  );
}

function CreateExamDialog({ onClose, onCreated }: { onClose: () => void; onCreated: (id: number) => void }) {
  const qc = useQueryClient();
  const types = useExamTypes();
  const scales = useScales();
  const classes = useClasses();
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState({
    name: "", exam_type_id: "", grading_scale_id: "", start_date: isoToday(), end_date: isoToday(),
    pass_percent: "33", max_grace_marks: "5", theory_max: "100", notes: "", rank_failed: false,
  });
  const [classIds, setClassIds] = useState<number[]>([]);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });
  const withSubjects = (classes.data ?? []).filter((c) => c.is_active);
  const badDates = f.end_date < f.start_date;
  const valid = f.name.trim().length >= 3 && f.exam_type_id && !badDates;
  const typeName = types.data?.find((t) => String(t.id) === f.exam_type_id)?.name;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="lg" title="New examination"
      description="Subjects of the chosen classes become the papers of the date sheet. You can set dates, times and marks afterwards."
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!valid} onClick={async () => {
        setBusy(true);
        try {
          const r = await api<any>("/exams", { body: {
            ...f, name: f.name.trim(), exam_type_id: Number(f.exam_type_id), grading_scale_id: f.grading_scale_id ? Number(f.grading_scale_id) : null,
            notes: f.notes || null, class_ids: classIds } });
          toast.success(`${r.name} created with ${r.papers} paper(s)`);
          qc.invalidateQueries({ queryKey: ["exams"] });
          onCreated(r.id);
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Create exam</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Exam type" required>
          <Select value={f.exam_type_id} onChange={(e) => {
            const t = types.data?.find((x) => String(x.id) === e.target.value);
            setF({ ...f, exam_type_id: e.target.value, name: f.name && f.name !== typeName ? f.name : (t?.name ?? "") });
          }}>
            <option value="">Choose…</option>
            {types.data?.filter((t) => t.is_active).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </Select>
        </Field>
        <Field label="Exam name" required hint="Shown on report cards, e.g. First Term Examination 2026"><Input value={f.name} onChange={set("name")} /></Field>
        <Field label="Starts" required><Input type="date" value={f.start_date} onChange={set("start_date")} /></Field>
        <Field label="Ends" required error={badDates ? "Ends before it starts" : undefined}><Input type="date" value={f.end_date} onChange={set("end_date")} /></Field>
        <Field label="Grading scale"><Select value={f.grading_scale_id} onChange={set("grading_scale_id")}>
          <option value="">Default scale</option>
          {scales.data?.filter((s) => s.is_active).map((s) => <option key={s.id} value={s.id}>{s.name}{s.is_default ? " (default)" : ""}</option>)}
        </Select></Field>
        <Field label="Overall pass percentage" hint="A student must also pass every subject"><Input type="number" min="0" max="100" value={f.pass_percent} onChange={set("pass_percent")} /></Field>
        <Field label="Maximum grace marks per paper" hint="Grace needs approval and a reason"><Input type="number" min="0" max="100" value={f.max_grace_marks} onChange={set("max_grace_marks")} /></Field>
        <Field label="Default marks per paper"><Input type="number" min="1" value={f.theory_max} onChange={set("theory_max")} /></Field>
        <div className="sm:col-span-2">
          <p className="mb-1.5 text-sm font-medium">Classes taking this exam</p>
          <div className="flex flex-wrap gap-1.5">
            {withSubjects.map((c) => {
              const on = classIds.includes(c.id);
              const none = !c.subject_ids?.length;
              return (
                <button key={c.id} type="button" disabled={none} title={none ? "No subjects assigned to this class (Classes page)" : undefined}
                  onClick={() => setClassIds(on ? classIds.filter((x) => x !== c.id) : [...classIds, c.id])}
                  className={`rounded-md border px-2.5 py-1 text-sm transition-colors disabled:opacity-40 ${on ? "border-primary bg-primary-soft text-primary" : "border-border hover:bg-surface-2"}`}>
                  {c.name}
                </button>
              );
            })}
          </div>
          <div className="mt-1.5 flex gap-3 text-xs">
            <button type="button" className="text-primary" onClick={() => setClassIds(withSubjects.filter((c) => c.subject_ids?.length).map((c) => c.id))}>Select all</button>
            <button type="button" className="text-muted" onClick={() => setClassIds([])}>Clear</button>
          </div>
        </div>
        <label className="flex items-center gap-2 text-sm sm:col-span-2">
          <input type="checkbox" checked={f.rank_failed} onChange={(e) => setF({ ...f, rank_failed: e.target.checked })} />
          Give positions to students who failed as well
        </label>
        <Field label="Notes" className="sm:col-span-2"><Textarea rows={2} value={f.notes} onChange={set("notes")} /></Field>
      </div>
    </Dialog>
  );
}
