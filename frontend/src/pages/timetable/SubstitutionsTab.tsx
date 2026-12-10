import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Printer, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Badge, Card, CardContent, Empty, Input, Select, Skeleton } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { errMsg } from "@/lib/hooks";
import { fmtDate, isoToday } from "@/lib/utils";

type Board = {
  date: string; working_day: boolean; absent: string[];
  periods: { entry_id: number; period: string; time: string; section: string; subject: string; absent_teacher: string;
    substitution_id: number | null; substitute_id: number | null; substitute: string | null;
    free_teachers: { id: number; name: string; periods_today: number }[] }[];
};

/** Daily arrangement: lessons of absent teachers (staff attendance or approved leave) and who covers them. */
export function SubstitutionsTab() {
  const qc = useQueryClient();
  const [on, setOn] = useState(isoToday());
  const [busy, setBusy] = useState<number | null>(null);
  const { data, isLoading } = useQuery({ queryKey: ["tt-subs", on], queryFn: () => api<Board>(`/timetable/substitutions?on=${on}`), enabled: !!on });
  const refresh = () => { qc.invalidateQueries({ queryKey: ["tt-subs", on] }); qc.invalidateQueries({ queryKey: ["tt-mine"] }); };
  const assign = async (entryId: number, subId: string) => {
    if (!subId) return;
    setBusy(entryId);
    try { await api("/timetable/substitutions", { body: { on_date: on, entry_id: entryId, substitute_id: Number(subId) } }); toast.success("Substitute assigned"); refresh(); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(null); }
  };
  const remove = async (id: number, entryId: number) => {
    setBusy(entryId);
    try { await api(`/timetable/substitutions/${id}`, { method: "DELETE" }); refresh(); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(null); }
  };
  const covered = data?.periods.filter((p) => p.substitute_id).length ?? 0;
  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <Input type="date" className="w-44" value={on} onChange={(e) => setOn(e.target.value)} aria-label="Date" />
        {data?.working_day && <p className="text-sm text-muted">{covered} of {data.periods.length} period(s) covered</p>}
        <Button variant="outline" className="ml-auto" disabled={!data?.working_day} onClick={() => openFile(`/timetable/substitutions/pdf?on=${on}`).catch((e) => toast.error(errMsg(e)))}><Printer /> Print arrangement sheet</Button>
      </div>
      {isLoading || !data ? <Skeleton className="h-48" /> : !data.working_day ? (
        <Card><Empty title={`${fmtDate(on)} is not a working day`} hint="It is a weekly off day or a holiday on the school calendar." /></Card>
      ) : (
        <>
          <p className="text-sm">
            <span className="text-muted">Absent or on leave: </span>
            {data.absent.length ? data.absent.map((n) => <Badge key={n} tone="warning" className="mr-1">{n}</Badge>) : <span className="text-muted">nobody — teachers are taken from staff attendance and approved leave</span>}
          </p>
          {data.periods.length === 0 ? <Card><Empty title="No lessons need a substitute" /></Card> : (
            <Card><CardContent className="overflow-x-auto pt-4">
              <table className="w-full min-w-[720px] text-sm">
                <thead><tr className="text-left text-xs text-muted"><th className="py-1">Period</th><th>Class</th><th>Subject</th><th>Absent teacher</th><th>Substitute</th></tr></thead>
                <tbody>
                  {data.periods.map((p) => (
                    <tr key={p.entry_id} className="border-t border-border">
                      <td className="py-2"><p className="font-medium">{p.period}</p><p className="num text-xs text-muted">{p.time}</p></td>
                      <td>{p.section}</td>
                      <td>{p.subject}</td>
                      <td>{p.absent_teacher}</td>
                      <td className="w-72">
                        {p.substitute ? (
                          <span className="flex items-center gap-2"><Badge tone="success">{p.substitute}</Badge>
                            <Button size="icon-sm" variant="ghost" disabled={busy === p.entry_id} aria-label={`Remove ${p.substitute}`} onClick={() => remove(p.substitution_id!, p.entry_id)}><X /></Button></span>
                        ) : (
                          <Select value="" disabled={busy === p.entry_id} onChange={(e) => assign(p.entry_id, e.target.value)} aria-label={`Substitute for ${p.section} ${p.period}`}>
                            <option value="">{p.free_teachers.length ? "Choose a free teacher…" : "No teacher is free"}</option>
                            {p.free_teachers.map((t) => <option key={t.id} value={t.id}>{t.name} · {t.periods_today} period(s) that day</option>)}
                          </Select>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-2 text-xs text-muted">Only teachers free in that period are listed, least busy first.</p>
            </CardContent></Card>
          )}
        </>
      )}
    </div>
  );
}
