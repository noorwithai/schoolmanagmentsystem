import { useMutation } from "@tanstack/react-query";
import { Calculator, Printer } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { Badge, Card, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { num, ordinal, useExams } from "@/lib/exams";
import { errMsg, useClasses } from "@/lib/hooks";

type AnnualRow = { student_id: number; full_name: string; admission_no: string; section_id: number; roll_no: number | null; percentage: string; grade: string;
  result: string; failed_subjects: number; class_position: number | null; exam_percentages: Record<string, string> };
type Annual = { class_id: number; exams: { id: number; name: string; weight: string }[]; students: AnnualRow[] };

export default function AnnualResultPage() {
  const { can } = useAuth();
  const classes = useClasses();
  const exams = useExams();
  const [classId, setClassId] = useState("");
  const [sectionId, setSectionId] = useState("");
  const [weights, setWeights] = useState<Record<number, string>>({});
  const compiled = (exams.data ?? []).filter((e) => e.status !== "open").sort((a, b) => a.start_date.localeCompare(b.start_date));
  const chosen = compiled.filter((e) => Number(weights[e.id]) > 0);
  const sum = chosen.reduce((t, e) => t + Number(weights[e.id]), 0);
  const cls = classes.data?.find((c) => String(c.id) === classId);
  const body = () => ({ class_id: Number(classId), section_id: sectionId ? Number(sectionId) : null, exams: chosen.map((e) => ({ exam_id: e.id, weight: weights[e.id] })) });
  const run = useMutation({ mutationFn: () => api<Annual>("/exams/annual", { body: body() }), onError: (e) => toast.error(errMsg(e)) });
  const valid = classId && chosen.length > 0 && Math.abs(sum - 100) < 0.001;
  const data = run.data;
  return (
    <>
      <PageHeader title="Annual result" subtitle="Combine compiled exams of this session into one weighted result and annual report card" />
      <Card className="mb-4 p-4">
        <div className="grid gap-4 md:grid-cols-[16rem_1fr]">
          <div className="space-y-3">
            <Field label="Class" required><Select value={classId} onChange={(e) => { setClassId(e.target.value); setSectionId(""); run.reset(); }}>
              <option value="">Choose…</option>{classes.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></Field>
            <Field label="Section"><Select value={sectionId} disabled={!cls} onChange={(e) => setSectionId(e.target.value)}>
              <option value="">Whole class</option>{cls?.sections.map((s) => <option key={s.id} value={s.id}>{cls.name} - {s.name}</option>)}</Select></Field>
          </div>
          <div>
            <p className="mb-1.5 text-sm font-medium">Exams and weights <span className={`num font-normal ${valid || !chosen.length ? "text-muted" : "text-danger"}`}>· total {sum}%</span></p>
            {compiled.length === 0 ? <p className="text-sm text-muted">No compiled exams in the current session yet.</p> : (
              <div className="space-y-1.5">
                {compiled.map((e) => (
                  <label key={e.id} className="flex items-center gap-3 text-sm">
                    <Input type="number" min="0" max="100" className="h-8 w-20" aria-label={`Weight of ${e.name}`} value={weights[e.id] ?? ""} placeholder="0"
                      onChange={(ev) => setWeights({ ...weights, [e.id]: ev.target.value })} />
                    <span>%</span><span className="flex-1">{e.name} <span className="text-xs text-muted">· {e.exam_type}</span></span>
                    {e.status !== "published" && <Badge tone="warning">not published</Badge>}
                  </label>
                ))}
              </div>
            )}
            <p className="mt-2 text-xs text-muted">Weights must add up to 100%, e.g. first term 30%, midterm 30%, final term 40%. A paper a student missed entirely is left out and the other weights scaled up.</p>
          </div>
        </div>
        <div className="mt-4 flex gap-2">
          <Button disabled={!valid} loading={run.isPending} onClick={() => run.mutate()}><Calculator /> Calculate</Button>
          {can("exams.print") && <Button variant="outline" disabled={!valid || !data} onClick={() => openFile("/exams/annual/report-cards", { body: body() }).catch((e) => toast.error(errMsg(e)))}><Printer /> Annual report cards</Button>}
        </div>
      </Card>
      {data && (
        <DataTable rows={data.students} rowKey={(r) => r.student_id} pageSize={100} empty="No compiled results for this class"
          columns={[
            { key: "r", header: "Roll", cell: (r: AnnualRow) => <span className="num text-muted">{r.roll_no ?? "—"}</span>, sortValue: (r) => r.roll_no ?? 0 },
            { key: "n", header: "Student", cell: (r: AnnualRow) => <div><p className="font-medium">{r.full_name}</p><p className="text-xs text-muted">{r.admission_no}</p></div>, sortValue: (r) => r.full_name },
            ...data.exams.map((e) => ({ key: `e${e.id}`, header: <span>{e.name}<span className="block text-xs font-normal">{num(e.weight)}%</span></span>, align: "right" as const,
              cell: (r: AnnualRow) => <span className="num">{r.exam_percentages[String(e.id)] ? num(r.exam_percentages[String(e.id)]) : "—"}</span> })),
            { key: "p", header: "Annual %", align: "right", cell: (r: AnnualRow) => <b className="num">{num(r.percentage)}</b>, sortValue: (r) => Number(r.percentage) },
            { key: "g", header: "Grade", align: "center", cell: (r: AnnualRow) => r.grade },
            { key: "pos", header: "Position", align: "center", cell: (r: AnnualRow) => <span className="num">{ordinal(r.class_position)}</span>, sortValue: (r) => r.class_position ?? 9999 },
            { key: "res", header: "Result", cell: (r: AnnualRow) => <Badge tone={r.result === "pass" ? "success" : "danger"}>{r.result === "pass" ? "Pass" : `Fail (${r.failed_subjects})`}</Badge> },
          ]} />
      )}
    </>
  );
}
