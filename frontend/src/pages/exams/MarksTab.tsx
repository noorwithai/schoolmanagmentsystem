import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleCheck, Lock, Save, Sparkles } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Card, Empty, Field, Input, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { num, type ExamDetailT } from "@/lib/exams";
import { errMsg } from "@/lib/hooks";
import { cn } from "@/lib/utils";

type Progress = { section_id: number; section: string; class_id: number; students: number;
  subjects: { subject_id: number; subject: string; entered: number; optional: boolean; can_enter: boolean }[] }[];
type SheetRow = { student_id: number; roll_no: number | null; full_name: string; admission_no: string; theory: string | null; practical: string | null;
  oral: string | null; is_absent: boolean; grace: string; grace_reason: string | null; obtained: string | null; remarks: string | null; entered: boolean };
type Sheet = { paper: any; section_id: number; section: string; subject: string; status: string; students: SheetRow[]; entered: number; total: number;
  can_edit: boolean; can_grace: boolean; max_grace: string };

export function MarksTab({ exam }: { exam: ExamDetailT }) {
  const progress = useQuery({ queryKey: ["exam-progress", String(exam.id)], queryFn: () => api<Progress>(`/exams/${exam.id}/progress`) });
  const [pick, setPick] = useState<{ section_id: number; subject_id: number } | null>(null);
  if (progress.isLoading) return <Skeleton className="h-40" />;
  const rows = progress.data ?? [];
  if (!rows.length) return <Card><Empty title="No sections to enter marks for" hint={exam.papers ? "You are not assigned to any class in this exam." : "Add papers on the Date sheet tab first."} /></Card>;
  return (
    <div className="space-y-4">
      <Card className="overflow-x-auto p-4">
        <p className="mb-2 text-sm text-muted">Choose a section and subject. Numbers show students with marks entered out of students on the roll.</p>
        <table className="w-full text-sm">
          <tbody className="divide-y divide-border">
            {rows.map((r) => (
              <tr key={r.section_id}>
                <td className="w-40 py-2 pe-3 align-top font-medium">{r.section}<span className="block text-xs font-normal text-muted">{r.students} students</span></td>
                <td className="py-2">
                  <div className="flex flex-wrap gap-1.5">
                    {r.subjects.map((s) => {
                      const done = r.students > 0 && s.entered >= r.students;
                      const active = pick?.section_id === r.section_id && pick.subject_id === s.subject_id;
                      return (
                        <button key={s.subject_id} type="button" onClick={() => setPick({ section_id: r.section_id, subject_id: s.subject_id })}
                          className={cn("flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs transition-colors",
                            active ? "border-primary bg-primary-soft text-primary" : "border-border hover:bg-surface-2",
                            !s.can_enter && "opacity-70")}>
                          {done ? <CircleCheck className="size-3.5 text-green-600" /> : !s.can_enter ? <Lock className="size-3" /> : null}
                          <span>{s.subject}{s.optional && " (opt.)"}</span>
                          <span className={cn("num", done ? "text-green-700 dark:text-green-400" : s.entered ? "text-amber-600" : "text-muted")}>{s.entered}/{r.students}</span>
                        </button>
                      );
                    })}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      {pick && <Marksheet key={`${pick.section_id}-${pick.subject_id}`} examId={exam.id} {...pick} />}
    </div>
  );
}

type Edit = { theory: string; practical: string; oral: string; is_absent: boolean; remarks: string };

function Marksheet({ examId, section_id, subject_id }: { examId: number; section_id: number; subject_id: number }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["marksheet", String(examId), section_id, subject_id],
    queryFn: () => api<Sheet>(`/exams/${examId}/marks?section_id=${section_id}&subject_id=${subject_id}`) });
  const [edits, setEdits] = useState<Record<number, Edit>>({});
  const [busy, setBusy] = useState(false);
  const [grace, setGrace] = useState<SheetRow | null>(null);
  useEffect(() => {
    if (q.data) setEdits(Object.fromEntries(q.data.students.map((s) => [s.student_id, {
      theory: s.theory !== null ? num(s.theory) : "", practical: s.practical !== null ? num(s.practical) : "",
      oral: s.oral !== null ? num(s.oral) : "", is_absent: s.is_absent, remarks: s.remarks ?? "" }])));
  }, [q.data]);
  const sheet = q.data;
  const parts = useMemo(() => sheet ? (["theory", "practical", "oral"] as const).filter((k) => Number(sheet.paper[`${k}_max`]) > 0) : [], [sheet]);
  if (q.isLoading || !sheet) return <Skeleton className="h-64" />;
  const max = (k: string) => Number(sheet.paper[`${k}_max`]);
  const rowErr = (e?: Edit) => e && !e.is_absent && parts.some((k) => e[k] !== "" && (Number(e[k]) < 0 || Number(e[k]) > max(k) || isNaN(Number(e[k]))));
  const dirty = sheet.students.filter((s) => {
    const e = edits[s.student_id];
    if (!e) return false;
    return e.is_absent !== s.is_absent || e.remarks !== (s.remarks ?? "") ||
      parts.some((k) => e[k] !== (s[k] !== null ? num(s[k]) : ""));
  });
  const hasErr = sheet.students.some((s) => rowErr(edits[s.student_id]));
  const editable = sheet.can_edit;
  const total = (e?: Edit) => !e ? "" : e.is_absent ? "ABS" : parts.every((k) => e[k] === "") ? "" : num(parts.reduce((t, k) => t + Number(e[k] || 0), 0));

  const save = async () => {
    setBusy(true);
    try {
      const r = await api<any>(`/exams/${examId}/marks`, { method: "PUT", body: { section_id, subject_id, rows: dirty.map((s) => {
        const e = edits[s.student_id];
        return { student_id: s.student_id, is_absent: e.is_absent, remarks: e.remarks || null,
          ...Object.fromEntries(parts.map((k) => [k, e.is_absent || e[k] === "" ? null : e[k]])) };
      }) } });
      toast.success(`Saved · ${r.changed} change(s)${r.cleared ? `, ${r.cleared} cleared` : ""}`);
      qc.invalidateQueries({ queryKey: ["marksheet", String(examId)] });
      qc.invalidateQueries({ queryKey: ["exam-progress", String(examId)] });
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };

  const onKey = (ev: React.KeyboardEvent<HTMLInputElement>) => {
    if (ev.key !== "Enter" && ev.key !== "ArrowDown" && ev.key !== "ArrowUp") return;
    ev.preventDefault();
    const [row, col] = (ev.currentTarget.dataset.cell ?? "0:0").split(":").map(Number);
    const next = document.querySelector<HTMLInputElement>(`[data-cell="${row + (ev.key === "ArrowUp" ? -1 : 1)}:${col}"]`);
    next?.focus(); next?.select();
  };

  return (
    <Card className="p-4">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <p className="font-medium">{sheet.section} · {sheet.subject}</p>
        <span className="text-xs text-muted">Max {num(sheet.paper.total_max)}{parts.length > 1 && ` (${parts.map((k) => `${k} ${num(sheet.paper[`${k}_max`])}`).join(", ")})`} · pass {num(sheet.paper.pass_marks)} · {sheet.entered}/{sheet.total} entered</span>
        {!editable && <Badge tone="neutral"><Lock className="size-3" /> {sheet.status !== "open" ? "Locked after compilation" : "View only"}</Badge>}
        {editable && hasErr && <span role="alert" className="ms-auto text-xs text-danger">Marks in red are out of range ({parts.map((k) => `${parts.length > 1 ? k + " " : ""}0–${num(sheet.paper[`${k}_max`])}`).join(", ")}). Fix them to save.</span>}
        {editable && <Button className={hasErr ? "" : "ms-auto"} loading={busy} disabled={!dirty.length || hasErr} onClick={save}><Save /> Save {dirty.length ? `(${dirty.length})` : ""}</Button>}
      </div>
      {editable && <p className="mb-2 text-xs text-muted">Enter or ↓ moves to the next student. Leave a row blank to keep it unentered; tick Absent for a student who missed the paper.</p>}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-xs text-muted"><tr className="border-b border-border">
            <th className="w-12 py-1.5 text-start font-medium">Roll</th><th className="text-start font-medium">Student</th>
            {parts.map((k) => <th key={k} className="w-24 text-start font-medium capitalize">{k} /{num(sheet.paper[`${k}_max`])}</th>)}
            <th className="w-16 text-center font-medium">Absent</th><th className="w-20 text-end font-medium">Total</th>
            <th className="w-20 text-end font-medium">Grace</th><th className="text-start font-medium ps-3">Remarks</th></tr></thead>
          <tbody className="divide-y divide-border">
            {sheet.students.map((s, ri) => {
              const e = edits[s.student_id];
              const err = rowErr(e);
              const t = total(e);
              const fail = t !== "" && t !== "ABS" && Number(t) + Number(s.grace) < Number(sheet.paper.pass_marks);
              return (
                <tr key={s.student_id} className={cn(err && "bg-red-500/5")}>
                  <td className="num py-1 text-muted">{s.roll_no ?? "—"}</td>
                  <td><p className="font-medium">{s.full_name}</p><p className="text-xs text-muted">{s.admission_no}</p></td>
                  {parts.map((k, ci) => (
                    <td key={k} className="pe-2">
                      <Input data-cell={`${ri}:${ci}`} onKeyDown={onKey} inputMode="decimal" className={cn("h-8 w-20", e && e[k] !== "" && (Number(e[k]) > max(k) || Number(e[k]) < 0) && "border-danger")}
                        aria-label={`${s.full_name} ${k}`} disabled={!editable || e?.is_absent} value={e?.[k] ?? ""}
                        onChange={(ev) => setEdits({ ...edits, [s.student_id]: { ...e, [k]: ev.target.value.replace(/[^0-9.]/g, "") } })} />
                    </td>
                  ))}
                  <td className="text-center"><input type="checkbox" aria-label={`${s.full_name} absent`} disabled={!editable} checked={!!e?.is_absent}
                    onChange={(ev) => setEdits({ ...edits, [s.student_id]: { ...e, is_absent: ev.target.checked } })} /></td>
                  <td className={cn("num text-end font-medium", fail && "text-danger", t === "ABS" && "text-amber-600")}>{t || <span className="text-muted">—</span>}</td>
                  <td className="text-end">
                    {Number(s.grace) > 0 && <span className="num text-xs" title={s.grace_reason ?? undefined}>+{num(s.grace)} </span>}
                    {sheet.can_grace && s.entered && !s.is_absent && <Button size="icon-sm" variant="ghost" aria-label={`Grace marks for ${s.full_name}`} onClick={() => setGrace(s)}><Sparkles /></Button>}
                  </td>
                  <td className="ps-3"><Input className="h-8 min-w-32" maxLength={100} disabled={!editable} aria-label={`${s.full_name} remarks`} value={e?.remarks ?? ""}
                    onChange={(ev) => setEdits({ ...edits, [s.student_id]: { ...e, remarks: ev.target.value } })} /></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {grace && <GraceDialog examId={examId} section_id={section_id} subject_id={subject_id} row={grace} maxGrace={sheet.max_grace} passMarks={sheet.paper.pass_marks}
        onClose={() => setGrace(null)} onSaved={() => qc.invalidateQueries({ queryKey: ["marksheet", String(examId)] })} />}
    </Card>
  );
}

function GraceDialog({ examId, section_id, subject_id, row, maxGrace, passMarks, onClose, onSaved }:
  { examId: number; section_id: number; subject_id: number; row: SheetRow; maxGrace: string; passMarks: string; onClose: () => void; onSaved: () => void }) {
  const [grace, setGrace] = useState(num(row.grace) || "0");
  const [reason, setReason] = useState(row.grace_reason ?? "");
  const [busy, setBusy] = useState(false);
  const raw = Number(row.obtained ?? 0) - Number(row.grace);
  const over = Number(grace) > Number(maxGrace);
  const needReason = Number(grace) > 0 && reason.trim().length < 3;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={`Grace marks · ${row.full_name}`}
      description={`Marks obtained ${num(raw)}, pass marks ${num(passMarks)}. Up to ${num(maxGrace)} grace marks are allowed per paper; the reason and your name are recorded in the audit log.`}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={over || needReason || Number(grace) < 0} onClick={async () => {
        setBusy(true);
        try { await api(`/exams/${examId}/grace`, { method: "PUT", body: { section_id, subject_id, student_id: row.student_id, grace, reason: reason.trim() || null } });
          toast.success(Number(grace) > 0 ? "Grace marks approved" : "Grace marks removed"); onSaved(); onClose(); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Approve</Button></>}>
      <div className="grid gap-3">
        <Field label="Grace marks" error={over ? `At most ${num(maxGrace)}` : undefined} hint={`New total ${num(raw + Number(grace || 0))}`}>
          <Input type="number" min="0" step="0.5" className="w-28" value={grace} onChange={(e) => setGrace(e.target.value)} /></Field>
        <Field label="Reason" required={Number(grace) > 0}><Input value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Borderline case, consistent class performance" /></Field>
      </div>
    </Dialog>
  );
}
