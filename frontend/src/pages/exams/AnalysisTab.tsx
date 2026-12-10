import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { DataTable } from "@/components/ui/data-table";
import { Card, Empty, Select, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { num, useScales, type ExamDetailT } from "@/lib/exams";

type Analysis = {
  students: number; passed: number; grades: Record<string, number>;
  subjects: { paper_id: number; class: string; class_id: number; subject: string; max_marks: string; students: number; absent: number;
    average_percent: string | null; highest: string | null; lowest: string | null; passed: number; pass_percent: string }[];
  sections: Group[]; classes: Group[];
};
type Group = { id: number; name: string; students: number; passed: number; pass_percent: string; average_percent: string; top_student: string; top_percent: string };

const axis = { fontSize: 11, fill: "var(--muted)" };

function Tip({ active, payload, label, fmt }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-border bg-surface px-3 py-2 text-xs shadow-md">
      <p className="text-muted">{label}</p>
      <p className="num font-semibold">{fmt(payload[0].value, payload[0].payload)}</p>
    </div>
  );
}

export function AnalysisTab({ exam }: { exam: ExamDetailT }) {
  const [classId, setClassId] = useState("");
  const scales = useScales();
  const compiled = exam.status !== "open";
  const q = useQuery({ enabled: compiled, queryKey: ["exam-analysis", String(exam.id), classId],
    queryFn: () => api<Analysis>(`/exams/${exam.id}/analysis${classId ? `?class_id=${classId}` : ""}`) });
  if (!compiled) return <Card><Empty title="Analysis appears after the result is compiled" /></Card>;
  if (q.error) return <Card><Empty title="Analysis is not available" hint={(q.error as Error).message} /></Card>;
  if (q.isLoading || !q.data) return <Skeleton className="h-64" />;
  const a = q.data;
  const order = scales.data?.find((s) => s.id === exam.grading_scale_id)?.bands.map((b) => b.grade) ?? Object.keys(a.grades).sort();
  const grades = order.map((g) => ({ grade: g, students: a.grades[g] ?? 0 }));
  const groups = classId ? a.sections : a.classes.length > 1 ? a.classes : a.sections;
  const groupLabel = classId || a.classes.length <= 1 ? "Section" : "Class";
  const passPct = a.students ? Math.round((a.passed * 1000) / a.students) / 10 : 0;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Select aria-label="Class" className="w-48" value={classId} onChange={(e) => setClassId(e.target.value)}>
          <option value="">All classes</option>
          {exam.classes_detail.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Select>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        {[["Students", a.students], ["Passed", a.passed], ["Pass rate", `${passPct}%`]].map(([l, v]) => (
          <Card key={l} className="p-3"><p className="text-xs text-muted">{l}</p><p className="num mt-0.5 text-2xl font-semibold">{v}</p></Card>
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card className="p-4">
          <p className="mb-2 text-sm font-medium">Grade distribution</p>
          <div className="h-56">
            <ResponsiveContainer>
              <BarChart data={grades} margin={{ left: 0, right: 8, top: 8 }} barCategoryGap="24%">
                <CartesianGrid vertical={false} stroke="var(--border)" />
                <XAxis dataKey="grade" tick={axis} tickLine={false} axisLine={false} />
                <YAxis tick={axis} tickLine={false} axisLine={false} width={32} allowDecimals={false} />
                <Tooltip cursor={{ fill: "var(--surface-2)" }} content={<Tip fmt={(v: number) => `${v} student${v === 1 ? "" : "s"}`} />} />
                <Bar dataKey="students" fill="var(--primary)" radius={[4, 4, 0, 0]} maxBarSize={32} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>
        <Card className="p-4">
          <p className="mb-2 text-sm font-medium">Average percentage by {groupLabel.toLowerCase()}</p>
          <div className="h-56">
            <ResponsiveContainer>
              <BarChart data={groups.map((g) => ({ name: g.name, avg: Number(g.average_percent), pass: g.pass_percent }))} margin={{ left: 0, right: 8, top: 8 }} barCategoryGap="24%">
                <CartesianGrid vertical={false} stroke="var(--border)" />
                <XAxis dataKey="name" tick={axis} tickLine={false} axisLine={false} interval={0}
                  tickFormatter={(v: string) => v.replace("Class ", "")}
                  {...(groups.length > 8 ? { angle: -40, textAnchor: "end", height: 48 } : {})} />
                <YAxis tick={axis} tickLine={false} axisLine={false} width={32} domain={[0, 100]} />
                <Tooltip cursor={{ fill: "var(--surface-2)" }} content={<Tip fmt={(v: number, p: any) => `${v}% average · ${num(p.pass)}% passed`} />} />
                <Bar dataKey="avg" fill="var(--primary)" radius={[4, 4, 0, 0]} maxBarSize={32} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>
      </div>
      <Card className="p-4">
        <p className="mb-2 text-sm font-medium">{groupLabel} comparison</p>
        <DataTable rows={groups} rowKey={(r) => r.id} pageSize={50}
          columns={[
            { key: "n", header: groupLabel, cell: (r: Group) => r.name, sortValue: (r) => r.name },
            { key: "s", header: "Students", align: "right", cell: (r: Group) => <span className="num">{r.students}</span> },
            { key: "p", header: "Passed", align: "right", cell: (r: Group) => <span className="num">{r.passed} ({num(r.pass_percent)}%)</span>, sortValue: (r) => Number(r.pass_percent) },
            { key: "a", header: "Average %", align: "right", cell: (r: Group) => <b className="num">{num(r.average_percent)}</b>, sortValue: (r) => Number(r.average_percent) },
            { key: "t", header: "Top student", cell: (r: Group) => <span>{r.top_student} <span className="num text-muted">({num(r.top_percent)}%)</span></span> },
          ]} />
      </Card>
      <Card className="p-4">
        <p className="mb-2 text-sm font-medium">Subject-wise analysis</p>
        <DataTable rows={a.subjects} rowKey={(r) => r.paper_id} pageSize={100}
          columns={[
            { key: "c", header: "Class", cell: (r) => r.class, sortValue: (r) => r.class_id },
            { key: "s", header: "Subject", cell: (r) => <span className="font-medium">{r.subject}</span>, sortValue: (r) => r.subject },
            { key: "m", header: "Max", align: "right", cell: (r) => <span className="num">{num(r.max_marks)}</span> },
            { key: "avg", header: "Average %", align: "right", cell: (r) => <b className="num">{r.average_percent ? num(r.average_percent) : "—"}</b>, sortValue: (r) => Number(r.average_percent ?? 0) },
            { key: "hi", header: "Highest", align: "right", cell: (r) => <span className="num">{num(r.highest) || "—"}</span> },
            { key: "lo", header: "Lowest", align: "right", cell: (r) => <span className="num">{num(r.lowest) || "—"}</span> },
            { key: "pp", header: "Passed", align: "right", cell: (r) => <span className={`num ${Number(r.pass_percent) < 60 ? "text-danger" : ""}`}>{r.passed}/{r.students} ({num(r.pass_percent)}%)</span>, sortValue: (r) => Number(r.pass_percent) },
            { key: "ab", header: "Absent", align: "right", cell: (r) => <span className="num text-muted">{r.absent || "—"}</span> },
          ]} />
      </Card>
    </div>
  );
}
