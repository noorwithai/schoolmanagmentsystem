import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Printer } from "lucide-react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { CERT_LABEL } from "@/components/documents/IssueCertificateDialog";
import { Button } from "@/components/ui/button";
import { Badge, Card, CardContent } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { num, ordinal } from "@/lib/exams";
import { errMsg } from "@/lib/hooks";
import { fmtDate } from "@/lib/utils";

type Hist = { exam_id: number; exam: string; exam_type: string; session: string; end_date: string; status: string; percentage: string; grade: string;
  gpa: string | null; result: string; section_position: number | null; total_obtained: string; total_max: string;
  subjects: { subject: string; percentage: string; grade: string; passed: boolean; is_absent: boolean }[] };

/** Exam history (performance over time) and certificates issued to the student. */
export function StudentAcademicTab({ studentId }: { studentId: number }) {
  const { can, me } = useAuth();
  const hist = useQuery({ queryKey: ["student-exams", studentId], enabled: can("exams.view"), queryFn: () => api<Hist[]>(`/exams/students/${studentId}/history`) });
  const docs = useQuery({ queryKey: ["issued-docs", "student", studentId], enabled: can("documents.view"),
    queryFn: () => api<{ items: any[] }>(`/documents/issued?subject_type=student&subject_id=${studentId}&page_size=50`) });
  const qc = useQueryClient();
  const df = me?.school.date_format;
  const rows = hist.data ?? [];
  return (
    <div className="space-y-4">
      {can("exams.view") && (
        <Card><CardContent className="pt-5">
          <h3 className="mb-3 text-sm font-semibold">Examination history</h3>
          {rows.length === 0 ? <p className="text-sm text-muted">No compiled exam results yet.</p> : (
            <>
              <div className="mb-4 flex h-28 items-end gap-2" aria-label="Percentage in each exam">
                {rows.map((r) => (
                  <div key={r.exam_id} className="flex flex-1 flex-col items-center gap-1" title={`${r.exam}: ${num(r.percentage)}%`}>
                    <span className="num text-xs">{num(r.percentage)}%</span>
                    <div className="w-full max-w-10 rounded-t bg-primary" style={{ height: `${Math.max(4, Number(r.percentage) * 0.8)}px` }} />
                  </div>
                ))}
              </div>
              <div className="overflow-x-auto">
              <table className="w-full min-w-[40rem] text-sm [&_td]:px-2 [&_th]:px-2 [&_td:first-child]:ps-0 [&_th:first-child]:ps-0">
                <thead className="text-xs text-muted"><tr className="border-b border-border">
                  <th className="py-1.5 text-start font-medium">Exam</th><th className="text-end font-medium">Marks</th><th className="text-end font-medium">%</th>
                  <th className="text-center font-medium">Grade</th><th className="text-center font-medium">Position</th><th className="text-start font-medium">Weak subjects</th><th /></tr></thead>
                <tbody className="divide-y divide-border">
                  {[...rows].reverse().map((r) => {
                    const weak = r.subjects.filter((s) => !s.passed || Number(s.percentage) < 50);
                    return (
                      <tr key={r.exam_id}>
                        <td className="py-1.5"><Link className="font-medium hover:text-primary" to={`/exams/${r.exam_id}`}>{r.exam}</Link>
                          <p className="text-xs text-muted">{r.session} · {fmtDate(r.end_date, df)}{r.status !== "published" && " · not published"}</p></td>
                        <td className="num whitespace-nowrap text-end">{num(r.total_obtained)}/{num(r.total_max)}</td>
                        <td className="num text-end font-medium">{num(r.percentage)}</td>
                        <td className="text-center">{r.grade}</td>
                        <td className="num text-center">{ordinal(r.section_position)}</td>
                        <td className="text-xs">{weak.length ? weak.map((s) => <span key={s.subject} className={`me-2 inline-block whitespace-nowrap ${s.passed ? "text-amber-600" : "text-danger"}`}>{s.subject} {s.is_absent ? "(abs)" : `${num(s.percentage)}%`}</span>) : <span className="text-muted">—</span>}</td>
                        <td className="whitespace-nowrap text-end">
                          <Badge tone={r.result === "pass" ? "success" : "danger"}>{r.result}</Badge>
                          {can("exams.print") && <Button size="icon-sm" variant="ghost" aria-label={`Report card for ${r.exam}`} onClick={() => openFile(`/exams/${r.exam_id}/report-cards?student_id=${studentId}`).catch((e) => toast.error(errMsg(e)))}><Printer /></Button>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              </div>
            </>
          )}
        </CardContent></Card>
      )}
      {can("documents.view") && (
        <Card><CardContent className="pt-5">
          <h3 className="mb-3 text-sm font-semibold">Certificates & cards issued</h3>
          {(docs.data?.items.length ?? 0) === 0 ? <p className="text-sm text-muted">None issued.</p> : (
            <ul className="divide-y divide-border">
              {docs.data!.items.map((d) => (
                <li key={d.id} className="flex items-center gap-3 py-2 text-sm">
                  <div className="flex-1"><p>{CERT_LABEL[d.doc_type] ?? d.title} <span className="num text-muted">{d.serial_no}</span></p>
                    <p className="text-xs text-muted">{fmtDate(d.issued_on, df)} · printed {d.print_count}×{d.revoked_reason && ` · revoked: ${d.revoked_reason}`}</p></div>
                  <Badge tone={d.status === "issued" ? "success" : "danger"}>{d.status === "issued" ? "valid" : "revoked"}</Badge>
                  {can("documents.print") && <Button size="icon-sm" variant="ghost" aria-label={`Print ${d.serial_no}`} onClick={() => openFile(`/documents/issued/${d.id}/pdf`).then(() => qc.invalidateQueries({ queryKey: ["issued-docs"] }), (e) => toast.error(errMsg(e)))}><Printer /></Button>}
                </li>
              ))}
            </ul>
          )}
        </CardContent></Card>
      )}
    </div>
  );
}
