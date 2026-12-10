import * as Tabs from "@radix-ui/react-tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BadgeCheck, CalendarRange, Check, Cog, Megaphone, Pencil, Sigma, Trash2, Undo2 } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Badge, Field, Input, PageHeader, Select, Skeleton, Textarea } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { num, useExamTypes, useScales, type ExamDetailT, type ExamStatus } from "@/lib/exams";
import { errMsg } from "@/lib/hooks";
import { cn, fmtDate } from "@/lib/utils";
import { AnalysisTab } from "./AnalysisTab";
import { DateSheetTab } from "./DateSheetTab";
import { MarksTab } from "./MarksTab";
import { ResultsTab } from "./ResultsTab";

export const tabCls = "border-b-2 border-transparent px-3 py-2 text-sm text-muted data-[state=active]:border-primary data-[state=active]:font-medium data-[state=active]:text-primary";
const STEPS: { key: ExamStatus; label: string }[] = [
  { key: "open", label: "Marks entry" }, { key: "compiled", label: "Compiled" },
  { key: "approved", label: "Approved" }, { key: "published", label: "Published" },
];

export function useExamRefresh(id: string | number) {
  const qc = useQueryClient();
  return () => {
    for (const k of [["exam", String(id)], ["exams"], ["exam-progress", String(id)], ["exam-results", String(id)], ["exam-analysis", String(id)], ["marksheet", String(id)]])
      qc.invalidateQueries({ queryKey: k });
  };
}

export default function ExamDetailPage() {
  const { id = "" } = useParams();
  const { can, me } = useAuth();
  const nav = useNavigate();
  const refresh = useExamRefresh(id);
  const { data: exam, isLoading, error } = useQuery({ queryKey: ["exam", id], queryFn: () => api<ExamDetailT>(`/exams/${id}`) });
  const [confirm, setConfirm] = useState<null | "compile" | "approve" | "publish" | "reopen" | "delete">(null);
  const [editing, setEditing] = useState(false);
  const [notify, setNotify] = useState(true);
  if (error) return <p className="text-danger">{errMsg(error)}</p>;
  if (isLoading || !exam) return <Skeleton className="h-64" />;
  const df = me?.school.date_format;
  const open = exam.status === "open";
  const stepIdx = STEPS.findIndex((s) => s.key === exam.status);
  const selfApprove = exam.compiled_by_id === me?.id;
  const defaultTab = can("exams.view") ? (open ? (exam.papers ? "marks" : "datesheet") : "results") : "marks";

  const act = async (kind: "compile" | "approve" | "publish" | "reopen" | "delete", reason?: string) => {
    try {
      if (kind === "delete") { await api(`/exams/${id}`, { method: "DELETE" }); toast.success("Exam deleted"); refresh(); nav("/exams"); return; }
      const body = kind === "reopen" ? { reason } : kind === "publish" ? { notify } : {};
      const r = await api<any>(`/exams/${id}/${kind}`, { body });
      toast.success({
        compile: `Result compiled: ${r.passed} of ${r.students} passed. It now needs approval by someone else.`,
        approve: "Result approved. Publish it when ready.",
        publish: r.queued ? `Result published · ${r.queued} message(s) queued to parents` : "Result published",
        reopen: "Exam reopened; marks can be corrected and the result compiled again",
      }[kind]);
      refresh();
    } catch (e) { toast.error(errMsg(e)); throw e; }
  };

  return (
    <>
      <PageHeader title={exam.name}
        subtitle={`${exam.exam_type} · ${fmtDate(exam.start_date, df)} – ${fmtDate(exam.end_date, df)} · ${exam.grading_scale ?? ""} · pass ${num(exam.pass_percent)}%`}
        actions={<>
          {exam.papers > 0 && <Button variant="outline" onClick={() => openFile(`/exams/${id}/date-sheet`).catch((e) => toast.error(errMsg(e)))}><CalendarRange /> Date sheet</Button>}
          {open && can("exams.edit") && <Button variant="outline" onClick={() => setEditing(true)}><Cog /> Settings</Button>}
          {open && can("exams.delete") && <Button variant="outline" onClick={() => setConfirm("delete")}><Trash2 /> Delete</Button>}
          {open && can("exams.edit") && <Button disabled={!exam.papers} onClick={() => setConfirm("compile")}><Sigma /> Compile result</Button>}
          {exam.status === "compiled" && can("exams.approve") && <Button disabled={selfApprove} title={selfApprove ? "You compiled this result; another person must approve it" : undefined} onClick={() => setConfirm("approve")}><BadgeCheck /> Approve</Button>}
          {exam.status === "approved" && can("exams.approve") && <Button onClick={() => setConfirm("publish")}><Megaphone /> Publish</Button>}
          {!open && can("exams.approve") && <Button variant="outline" onClick={() => setConfirm("reopen")}><Undo2 /> Reopen</Button>}
        </>} />

      <ol className="mb-5 flex flex-wrap items-center gap-2 text-sm" aria-label="Result workflow">
        {STEPS.map((s, i) => {
          // the last step is done, not "in progress", once the result is published
          const done = i < stepIdx || (i === stepIdx && i === STEPS.length - 1)
          return (
          <li key={s.key} className="flex items-center gap-2">
            <span className={cn("flex size-6 items-center justify-center rounded-full border text-xs", done ? "border-primary bg-primary text-primary-fg" : i === stepIdx ? "border-primary text-primary" : "border-border text-muted")}>
              {done ? <Check className="size-3.5" /> : i + 1}
            </span>
            <span className={i === stepIdx ? "font-medium" : "text-muted"}>{s.label}</span>
            {i < STEPS.length - 1 && <span className="mx-1 h-px w-6 bg-border" />}
          </li>
          )
        })}
        <li className="ms-auto text-xs text-muted">
          {exam.published_at ? `Published ${fmtDate(exam.published_at, df)}` : exam.approved_at ? `Approved ${fmtDate(exam.approved_at, df)}` : exam.compiled_at ? `Compiled ${fmtDate(exam.compiled_at, df)}` : `Grace up to ${num(exam.max_grace_marks)} per paper`}
        </li>
      </ol>
      {exam.status === "compiled" && selfApprove && can("exams.approve") && (
        <div className="mb-4 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-sm">You compiled this result, so a different person with approval rights must approve it.</div>
      )}
      {!open && (
        <div className="mb-4 rounded-lg border border-border bg-surface-2 px-4 py-2.5 text-sm text-muted">Marks are locked. To correct a mark, reopen the exam (a reason is recorded), fix it and compile again; verification codes and remarks are kept.</div>
      )}

      <Tabs.Root defaultValue={defaultTab}>
        <Tabs.List className="mb-4 flex flex-wrap gap-1 border-b border-border no-print">
          {can("exams.view") && <Tabs.Trigger value="datesheet" className={tabCls}>Date sheet</Tabs.Trigger>}
          {can("marks.view") && <Tabs.Trigger value="marks" className={tabCls}>Marks entry</Tabs.Trigger>}
          {can("exams.view") && <Tabs.Trigger value="results" className={tabCls}>Results</Tabs.Trigger>}
          {can("exams.view") && <Tabs.Trigger value="analysis" className={tabCls}>Analysis</Tabs.Trigger>}
        </Tabs.List>
        {can("exams.view") && <Tabs.Content value="datesheet"><DateSheetTab exam={exam} onChanged={refresh} /></Tabs.Content>}
        {can("marks.view") && <Tabs.Content value="marks"><MarksTab exam={exam} /></Tabs.Content>}
        {can("exams.view") && <Tabs.Content value="results"><ResultsTab exam={exam} /></Tabs.Content>}
        {can("exams.view") && <Tabs.Content value="analysis"><AnalysisTab exam={exam} /></Tabs.Content>}
      </Tabs.Root>

      {editing && <EditExamDialog exam={exam} onClose={() => setEditing(false)} onSaved={refresh} />}
      <ConfirmDialog open={confirm === "compile"} onOpenChange={(o) => !o && setConfirm(null)} title="Compile the result?" confirmLabel="Compile"
        message="Totals, percentages, grades, positions and attendance are calculated for every student and marks are locked. Every student needs a mark or ‘absent’ in each compulsory subject; you will be told what is missing."
        onConfirm={() => act("compile")} />
      <ConfirmDialog open={confirm === "approve"} onOpenChange={(o) => !o && setConfirm(null)} title="Approve this result?" confirmLabel="Approve"
        message="Check the results and analysis first. After approval the result can be published to parents." onConfirm={() => act("approve")} />
      <ConfirmDialog open={confirm === "publish"} onOpenChange={(o) => !o && setConfirm(null)} title="Publish the result?" confirmLabel="Publish"
        message={<div className="space-y-2"><p>Report cards stop showing “provisional” and the QR codes on them verify as valid.</p>
          <label className="flex items-center gap-2"><input type="checkbox" checked={notify} onChange={(e) => setNotify(e.target.checked)} /> Send the result to parents by SMS/WhatsApp (only those who consented)</label></div>}
        onConfirm={() => act("publish")} />
      <ConfirmDialog open={confirm === "reopen"} onOpenChange={(o) => !o && setConfirm(null)} danger requireReason title="Reopen this exam?" confirmLabel="Reopen"
        message="The result returns to marks entry. It must be compiled, approved and published again. Parents who were already notified are not messaged again for the same exam."
        onConfirm={(reason) => act("reopen", reason)} />
      <ConfirmDialog open={confirm === "delete"} onOpenChange={(o) => !o && setConfirm(null)} danger title="Delete this exam?" confirmLabel="Delete"
        message="Only possible while no marks have been entered. The date sheet is removed." onConfirm={() => act("delete")} />
    </>
  );
}

function EditExamDialog({ exam, onClose, onSaved }: { exam: ExamDetailT; onClose: () => void; onSaved: () => void }) {
  const types = useExamTypes();
  const scales = useScales();
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState({
    name: exam.name, exam_type_id: String(exam.exam_type_id), grading_scale_id: String(exam.grading_scale_id),
    start_date: exam.start_date, end_date: exam.end_date, attendance_from: exam.attendance_from ?? "",
    pass_percent: num(exam.pass_percent), max_grace_marks: num(exam.max_grace_marks), rank_failed: exam.rank_failed, notes: exam.notes ?? "",
  });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="lg" title="Exam settings"
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={f.name.trim().length < 3 || f.end_date < f.start_date} onClick={async () => {
        setBusy(true);
        try {
          await api(`/exams/${exam.id}`, { method: "PUT", body: { ...f, exam_type_id: Number(f.exam_type_id), grading_scale_id: Number(f.grading_scale_id), attendance_from: f.attendance_from || null, notes: f.notes || null } });
          toast.success("Exam updated"); onSaved(); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}><Pencil /> Save</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Exam name" required className="sm:col-span-2"><Input value={f.name} onChange={set("name")} /></Field>
        <Field label="Exam type"><Select value={f.exam_type_id} onChange={set("exam_type_id")}>{types.data?.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</Select></Field>
        <Field label="Grading scale"><Select value={f.grading_scale_id} onChange={set("grading_scale_id")}>{scales.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</Select></Field>
        <Field label="Starts"><Input type="date" value={f.start_date} onChange={set("start_date")} /></Field>
        <Field label="Ends" error={f.end_date < f.start_date ? "Ends before it starts" : undefined}><Input type="date" value={f.end_date} onChange={set("end_date")} /></Field>
        <Field label="Count attendance from" hint="Blank = start of the session"><Input type="date" value={f.attendance_from} onChange={set("attendance_from")} /></Field>
        <Field label="Overall pass percentage"><Input type="number" min="0" max="100" value={f.pass_percent} onChange={set("pass_percent")} /></Field>
        <Field label="Maximum grace marks per paper"><Input type="number" min="0" max="100" value={f.max_grace_marks} onChange={set("max_grace_marks")} /></Field>
        <label className="flex items-center gap-2 self-end pb-2 text-sm"><input type="checkbox" checked={f.rank_failed} onChange={(e) => setF({ ...f, rank_failed: e.target.checked })} /> Rank failed students too</label>
        <Field label="Notes" className="sm:col-span-2"><Textarea rows={2} value={f.notes} onChange={set("notes")} /></Field>
      </div>
      <p className="mt-3 text-xs text-muted"><Badge tone="info">Note</Badge> Changes take effect when the result is compiled.</p>
    </Dialog>
  );
}
