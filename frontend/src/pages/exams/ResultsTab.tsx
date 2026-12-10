import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, MessageSquareText, Printer } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Card, Empty, Field, Select, Textarea } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { num, ordinal, type ExamDetailT } from "@/lib/exams";
import { errMsg } from "@/lib/hooks";

export type ResultRow = {
  id: number; student_id: number; full_name: string; admission_no: string; father_name: string; section_id: number; section: string; class_id: number;
  roll_no: number | null; total_max: string; total_obtained: string; percentage: string; grade: string; gpa: string | null; result: "pass" | "fail";
  failed_subjects: number; section_position: number | null; class_position: number | null; attendance: string | null;
  teacher_remarks: string | null; principal_remarks: string | null;
  subjects: { subject_id: number; subject: string; max: string; obtained: string; grace: string; percentage: string; grade: string; passed: boolean; is_absent: boolean; position: number | null }[];
};

export function ResultsTab({ exam }: { exam: ExamDetailT }) {
  const { can } = useAuth();
  const [sectionId, setSectionId] = useState<string>(exam.sections[0] ? String(exam.sections[0].id) : "");
  const [orientation, setOrientation] = useState("");
  const [remarks, setRemarks] = useState<ResultRow | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const compiled = exam.status !== "open";
  const q = useQuery({ enabled: compiled, queryKey: ["exam-results", String(exam.id), sectionId],
    queryFn: () => api<ResultRow[]>(`/exams/${exam.id}/results${sectionId ? `?section_id=${sectionId}` : ""}`) });
  if (!compiled) return <Card><Empty title="The result has not been compiled yet" hint="When all marks are in, compile the result from the top of the page. Results, positions and report cards appear here." /></Card>;
  const rows = q.data ?? [];
  const passed = rows.filter((r) => r.result === "pass").length;
  const cards = (extra: string) => openFile(`/exams/${exam.id}/report-cards?${extra}${orientation ? `&orientation=${orientation}` : ""}`).catch((e) => toast.error(errMsg(e)));
  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Select aria-label="Section" className="w-48" value={sectionId} onChange={(e) => setSectionId(e.target.value)}>
          {exam.sections.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
          {can("exams.view") && exam.sections.length > 1 && <option value="">All sections</option>}
        </Select>
        {rows.length > 0 && <span className="text-sm text-muted">{passed}/{rows.length} passed ({Math.round((passed * 100) / rows.length)}%)</span>}
        <div className="ms-auto flex flex-wrap gap-2">
          {can("exams.print") && <>
            <Select aria-label="Page orientation" className="w-36" value={orientation} onChange={(e) => setOrientation(e.target.value)}>
              <option value="">Template layout</option><option value="portrait">A4 portrait</option><option value="landscape">A4 landscape</option>
            </Select>
            <Button variant="outline" disabled={!rows.length} onClick={() => cards(sectionId ? `section_id=${sectionId}` : "")}><Printer /> Report cards ({rows.length})</Button>
          </>}
          {can("exams.export") && <Button variant="outline" onClick={() => openFile(`/exams/${exam.id}/results/export${sectionId ? `?section_id=${sectionId}` : ""}`, { download: `results-${exam.id}.xlsx` }).catch((e) => toast.error(errMsg(e)))}><Download /> Excel</Button>}
        </div>
      </div>
      {exam.status !== "published" && <p className="mb-3 text-xs text-muted">Report cards print with a “provisional” watermark until the result is published.</p>}
      <DataTable rows={rows} loading={q.isLoading} rowKey={(r) => r.id} pageSize={100} onRowClick={(r) => setOpen(open === r.id ? null : r.id)} empty="No students in this section"
        columns={[
          { key: "roll", header: "Roll", cell: (r: ResultRow) => <span className="num text-muted">{r.roll_no ?? "—"}</span>, sortValue: (r) => r.roll_no ?? 0 },
          { key: "n", header: "Student", cell: (r: ResultRow) => (
            <div><p className="font-medium">{r.full_name}</p><p className="text-xs text-muted">{r.admission_no}{!sectionId && ` · ${r.section}`}</p>
              {open === r.id && <SubjectBreakdown r={r} />}</div>), sortValue: (r) => r.full_name },
          { key: "t", header: "Marks", align: "right", cell: (r: ResultRow) => <span className="num">{num(r.total_obtained)}/{num(r.total_max)}</span>, sortValue: (r) => Number(r.total_obtained) },
          { key: "p", header: "%", align: "right", cell: (r: ResultRow) => <b className="num">{num(r.percentage)}</b>, sortValue: (r) => Number(r.percentage) },
          { key: "g", header: "Grade", align: "center", cell: (r: ResultRow) => <span>{r.grade}{r.gpa && <span className="num block text-xs text-muted">GPA {r.gpa}</span>}</span>, sortValue: (r) => Number(r.percentage) },
          { key: "pos", header: "Position", align: "center", cell: (r: ResultRow) => <span className="num">{ordinal(r.section_position)}{r.class_position && r.class_position !== r.section_position ? <span className="block text-xs text-muted">class {ordinal(r.class_position)}</span> : null}</span>, sortValue: (r) => r.section_position ?? 9999 },
          { key: "r", header: "Result", cell: (r: ResultRow) => <Badge tone={r.result === "pass" ? "success" : "danger"}>{r.result === "pass" ? "Pass" : `Fail${r.failed_subjects ? ` (${r.failed_subjects})` : ""}`}</Badge>, sortValue: (r) => r.result },
          { key: "att", header: "Attendance", align: "right", cell: (r: ResultRow) => <span className="num text-xs text-muted">{r.attendance ?? "—"}</span> },
          { key: "a", header: "", align: "right", cell: (r: ResultRow) => (
            <div className="flex justify-end gap-1" onClick={(e) => e.stopPropagation()}>
              {can("marks.edit") && exam.status !== "published" && <Button size="icon-sm" variant="ghost" aria-label={`Remarks for ${r.full_name}`} title={r.teacher_remarks ?? "Add remarks"} onClick={() => setRemarks(r)}><MessageSquareText className={r.teacher_remarks || r.principal_remarks ? "text-primary" : undefined} /></Button>}
              {can("exams.print") && <Button size="icon-sm" variant="ghost" aria-label={`Report card of ${r.full_name}`} onClick={() => cards(`student_id=${r.student_id}`)}><Printer /></Button>}
            </div>) },
        ]} />
      {remarks && <RemarksDialog examId={exam.id} row={remarks} onClose={() => setRemarks(null)} />}
    </>
  );
}

function SubjectBreakdown({ r }: { r: ResultRow }) {
  return (
    <div className="mt-2 grid max-w-xl grid-cols-[1fr_auto_auto_auto] gap-x-4 gap-y-0.5 text-xs">
      {r.subjects.map((s) => (
        <div key={s.subject_id} className="contents">
          <span>{s.subject}</span>
          <span className="num text-end">{s.is_absent ? "ABS" : `${num(s.obtained)}/${num(s.max)}`}{Number(s.grace) > 0 && <span className="text-muted"> (+{num(s.grace)})</span>}</span>
          <span className="text-center">{s.grade}</span>
          <span className={s.passed ? "text-muted" : "text-danger"}>{s.is_absent ? "Absent" : s.passed ? `pos ${ordinal(s.position)}` : "Fail"}</span>
        </div>
      ))}
    </div>
  );
}

function RemarksDialog({ examId, row, onClose }: { examId: number; row: ResultRow; onClose: () => void }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const [t, setT] = useState(row.teacher_remarks ?? "");
  const [p, setP] = useState(row.principal_remarks ?? "");
  const [busy, setBusy] = useState(false);
  const principal = can("exams.approve");
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={`Remarks · ${row.full_name}`} description={`${num(row.percentage)}% · grade ${row.grade}. Without teacher remarks the grade's remark is printed.`}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} onClick={async () => {
        setBusy(true);
        try {
          await api(`/exams/${examId}/results/${row.id}/remarks`, { method: "PUT", body: { teacher_remarks: t || null, principal_remarks: principal ? p || null : row.principal_remarks } });
          toast.success("Remarks saved"); qc.invalidateQueries({ queryKey: ["exam-results", String(examId)] }); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button></>}>
      <div className="grid gap-3">
        <Field label="Class teacher's remarks"><Textarea rows={2} maxLength={300} value={t} onChange={(e) => setT(e.target.value)} /></Field>
        <Field label="Principal's remarks" hint={principal ? undefined : "Written by the principal or examination approver"}><Textarea rows={2} maxLength={300} disabled={!principal} value={p} onChange={(e) => setP(e.target.value)} /></Field>
      </div>
    </Dialog>
  );
}
