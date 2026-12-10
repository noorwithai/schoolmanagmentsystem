import { CalendarRange, Pencil, Plus, Printer, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Card, Empty, Input } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { num, useSubjects, type ExamDetailT, type PaperT } from "@/lib/exams";
import { errMsg, useClasses } from "@/lib/hooks";
import { fmtDate } from "@/lib/utils";

export function DateSheetTab({ exam, onChanged }: { exam: ExamDetailT; onChanged: () => void }) {
  const { can, me } = useAuth();
  const [edit, setEdit] = useState<{ id: number; name: string } | null>(null);
  const [adding, setAdding] = useState(false);
  const editable = exam.status === "open" && can("exams.edit");
  const df = me?.school.date_format;
  return (
    <div className="space-y-4">
      {editable && <div className="flex justify-end"><Button variant="outline" onClick={() => setAdding(true)}><Plus /> Add classes</Button></div>}
      {!exam.classes_detail.length && <Card><Empty icon={<CalendarRange />} title="No papers yet" hint="Add the classes that take this exam; each class subject becomes a paper." /></Card>}
      {exam.classes_detail.map((c) => {
        const papers = exam.papers_detail.filter((p) => p.class_id === c.id)
          .sort((a, b) => (a.paper_date ?? "9999").localeCompare(b.paper_date ?? "9999") || (a.start_time ?? "").localeCompare(b.start_time ?? ""));
        const sections = exam.sections.filter((s) => s.class_id === c.id);
        return (
          <Card key={c.id} className="p-4">
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <p className="font-medium">{c.name}</p>
              <span className="text-xs text-muted">{papers.length} paper(s) · {num(papers.reduce((t, p) => t + Number(p.total_max), 0))} marks</span>
              <div className="ms-auto flex flex-wrap gap-1.5">
                <Button size="sm" variant="ghost" onClick={() => openFile(`/exams/${exam.id}/date-sheet?class_id=${c.id}`).catch((e) => toast.error(errMsg(e)))}><Printer /> Date sheet</Button>
                {can("exams.print") && sections.map((s) => (
                  <Button key={s.id} size="sm" variant="ghost" onClick={() => openFile(`/exams/${exam.id}/roll-slips?section_id=${s.id}`).catch((e) => toast.error(errMsg(e)))}>
                    <Printer /> Roll slips {s.label.split(" - ").pop()}
                  </Button>))}
                {editable && <Button size="sm" variant="outline" onClick={() => setEdit(c)}><Pencil /> Edit</Button>}
              </div>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-xs text-muted"><tr className="border-b border-border text-start">
                  <th className="py-1.5 text-start font-medium">Date</th><th className="text-start font-medium">Subject</th><th className="text-start font-medium">Time</th>
                  <th className="text-end font-medium">Theory</th><th className="text-end font-medium">Practical</th><th className="text-end font-medium">Oral</th>
                  <th className="text-end font-medium">Total</th><th className="text-end font-medium">Pass</th></tr></thead>
                <tbody className="divide-y divide-border">
                  {papers.map((p) => (
                    <tr key={p.id}>
                      <td className="py-1.5">{p.paper_date ? <span className="num">{fmtDate(p.paper_date, df)} <span className="text-muted">{new Date(p.paper_date + "T00:00").toLocaleDateString(undefined, { weekday: "short" })}</span></span> : <span className="text-muted">Not set</span>}</td>
                      <td>{p.subject}</td>
                      <td className="num">{p.start_time ? `${p.start_time}–${p.end_time ?? ""}` : <span className="text-muted">—</span>}</td>
                      <td className="num text-end">{num(p.theory_max) || "—"}</td>
                      <td className="num text-end">{Number(p.practical_max) ? num(p.practical_max) : "—"}</td>
                      <td className="num text-end">{Number(p.oral_max) ? num(p.oral_max) : "—"}</td>
                      <td className="num text-end font-medium">{num(p.total_max)}</td>
                      <td className="num text-end">{num(p.pass_marks)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        );
      })}
      {edit && <PapersDialog exam={exam} cls={edit} onClose={() => setEdit(null)} onSaved={onChanged} />}
      {adding && <AddClassesDialog exam={exam} onClose={() => setAdding(false)} onSaved={onChanged} />}
    </div>
  );
}

type Row = { subject_id: number; paper_date: string; start_time: string; end_time: string; venue: string; theory_max: string; practical_max: string; oral_max: string; pass_marks: string };

function PapersDialog({ exam, cls, onClose, onSaved }: { exam: ExamDetailT; cls: { id: number; name: string }; onClose: () => void; onSaved: () => void }) {
  const subjects = useSubjects();
  const classes = useClasses();
  const names = Object.fromEntries((subjects.data ?? []).map((s) => [s.id, s.name]));
  const taught = classes.data?.find((c) => c.id === cls.id)?.subject_ids ?? [];
  const [rows, setRows] = useState<Row[]>(exam.papers_detail.filter((p) => p.class_id === cls.id).map((p: PaperT) => ({
    subject_id: p.subject_id, paper_date: p.paper_date ?? "", start_time: p.start_time ?? "", end_time: p.end_time ?? "", venue: p.venue ?? "",
    theory_max: num(p.theory_max), practical_max: num(p.practical_max), oral_max: num(p.oral_max), pass_marks: num(p.pass_marks),
  })));
  const [busy, setBusy] = useState(false);
  const upd = (i: number, k: keyof Row, v: string) => setRows(rows.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  const missing = taught.filter((s) => !rows.some((r) => r.subject_id === s));
  const errs = rows.map((r) => {
    const total = Number(r.theory_max || 0) + Number(r.practical_max || 0) + Number(r.oral_max || 0);
    if (total <= 0) return "No marks";
    if (Number(r.pass_marks) > total) return "Pass > total";
    if (r.paper_date && (r.paper_date < exam.start_date || r.paper_date > exam.end_date)) return "Outside exam dates";
    if (r.start_time && r.end_time && r.end_time <= r.start_time) return "Ends before start";
    return null;
  });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="xl" title={`Date sheet · ${cls.name}`}
      description={`Exam runs ${exam.start_date} to ${exam.end_date}. A paper that already has marks cannot be removed or have its maximum lowered below marks entered.`}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={errs.some(Boolean)} onClick={async () => {
        setBusy(true);
        try {
          await api(`/exams/${exam.id}/papers`, { method: "PUT", body: { class_id: cls.id, papers: rows.map((r) => ({
            ...r, theory_max: r.theory_max || "0", practical_max: r.practical_max || "0", oral_max: r.oral_max || "0", pass_marks: r.pass_marks || "0",
            paper_date: r.paper_date || null })) } });
          toast.success("Date sheet saved"); onSaved(); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save date sheet</Button></>}>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-xs text-muted"><tr>
            <th className="pb-1.5 text-start font-medium">Subject</th><th className="text-start font-medium">Date</th><th className="text-start font-medium">Start</th><th className="text-start font-medium">End</th>
            <th className="text-start font-medium">Theory</th><th className="text-start font-medium">Practical</th><th className="text-start font-medium">Oral</th><th className="text-start font-medium">Pass marks</th><th /></tr></thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={r.subject_id} className="align-top">
                <td className="py-1 pe-2"><p className="pt-2 font-medium">{names[r.subject_id] ?? r.subject_id}</p>{errs[i] && <p className="text-xs text-danger">{errs[i]}</p>}</td>
                <td className="pe-1"><Input type="date" min={exam.start_date} max={exam.end_date} value={r.paper_date} onChange={(e) => upd(i, "paper_date", e.target.value)} /></td>
                <td className="pe-1"><Input type="time" className="w-28" value={r.start_time} onChange={(e) => upd(i, "start_time", e.target.value)} /></td>
                <td className="pe-1"><Input type="time" className="w-28" value={r.end_time} onChange={(e) => upd(i, "end_time", e.target.value)} /></td>
                {(["theory_max", "practical_max", "oral_max", "pass_marks"] as const).map((k) => (
                  <td key={k} className="pe-1"><Input type="number" min="0" className="w-20" aria-label={`${names[r.subject_id]} ${k.replace("_", " ")}`} value={r[k]} onChange={(e) => upd(i, k, e.target.value)} /></td>
                ))}
                <td><Button size="icon" variant="ghost" aria-label={`Remove ${names[r.subject_id]}`} onClick={() => setRows(rows.filter((_, j) => j !== i))}><Trash2 /></Button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {missing.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
          <span className="text-muted">Add subject:</span>
          {missing.map((s) => <Button key={s} size="sm" variant="outline" onClick={() => setRows([...rows, { subject_id: s, paper_date: "", start_time: "", end_time: "", venue: "", theory_max: "100", practical_max: "0", oral_max: "0", pass_marks: String(Math.round(Number(exam.pass_percent))) }])}><Plus /> {names[s]}</Button>)}
        </div>
      )}
    </Dialog>
  );
}

function AddClassesDialog({ exam, onClose, onSaved }: { exam: ExamDetailT; onClose: () => void; onSaved: () => void }) {
  const classes = useClasses();
  const have = new Set(exam.classes_detail.map((c) => c.id));
  const options = (classes.data ?? []).filter((c) => c.is_active && !have.has(c.id) && c.subject_ids?.length);
  const [ids, setIds] = useState<number[]>([]);
  const [marks, setMarks] = useState("100");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title="Add classes to the exam" description="Each subject of the class becomes a paper. Set dates and marks afterwards."
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!ids.length || Number(marks) <= 0} onClick={async () => {
        setBusy(true);
        try { await api(`/exams/${exam.id}/papers/generate`, { body: { class_ids: ids, theory_max: marks } }); toast.success("Papers added"); onSaved(); onClose(); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Add papers</Button></>}>
      {options.length === 0 ? <p className="text-sm text-muted">Every class with subjects is already in this exam.</p> : (
        <div className="space-y-3">
          <div className="flex flex-wrap gap-1.5">
            {options.map((c) => {
              const on = ids.includes(c.id);
              return <button key={c.id} type="button" onClick={() => setIds(on ? ids.filter((x) => x !== c.id) : [...ids, c.id])}
                className={`rounded-md border px-2.5 py-1 text-sm ${on ? "border-primary bg-primary-soft text-primary" : "border-border hover:bg-surface-2"}`}>{c.name}</button>;
            })}
          </div>
          <label className="flex items-center gap-2 text-sm">Marks per paper <Input type="number" min="1" className="w-24" value={marks} onChange={(e) => setMarks(e.target.value)} /></label>
        </div>
      )}
    </Dialog>
  );
}
