import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCheck, Save } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, Empty, Field, Input, PageHeader, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import { cn, isoToday } from "@/lib/utils";
import { STATUSES } from "./AttendancePage";

type Row = { employee_id: number; employee_no: string; full_name: string; designation: string; status: string | null; check_in: string | null; check_out: string | null };

export default function StaffAttendancePage() {
  const { can } = useAuth();
  const { t } = useI18n();
  const qc = useQueryClient();
  const [date, setDate] = useState(isoToday());
  const [rows, setRows] = useState<Record<number, { status: string; check_in: string; check_out: string }>>({});
  const [busy, setBusy] = useState(false);
  const { data, isLoading } = useQuery({ queryKey: ["staff-att", date], queryFn: () => api<{ employees: Row[] }>(`/attendance/employees?date=${date}`) });
  useEffect(() => {
    if (data) setRows(Object.fromEntries(data.employees.map((e) => [e.employee_id, { status: e.status ?? "", check_in: e.check_in ?? "", check_out: e.check_out ?? "" }])));
  }, [data]);
  const canMark = can("staff_attendance.create");
  const save = async () => {
    const records = Object.entries(rows).filter(([, v]) => v.status).map(([id, v]) => ({ employee_id: Number(id), status: v.status, check_in: v.check_in || null, check_out: v.check_out || null }));
    if (!records.length) return toast.error("Mark at least one employee");
    setBusy(true);
    try { const r = await api<any>("/attendance/employees", { body: { date, records } }); toast.success(`Saved ${r.saved} records`); qc.invalidateQueries({ queryKey: ["staff-att", date] }); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const upd = (id: number, k: string, v: string) => setRows((r) => ({ ...r, [id]: { ...r[id], [k]: v } }));
  return (
    <>
      <PageHeader title={t("Staff attendance")} subtitle="Teachers and support staff"
        actions={canMark && <>
          <Button variant="outline" onClick={() => setRows((r) => Object.fromEntries(Object.entries(r).map(([k, v]) => [k, { ...v, status: "present" }])))}><CheckCheck /> {t("Mark all present")}</Button>
          <Button onClick={save} loading={busy}><Save /> {t("Save")}</Button>
        </>} />
      <div className="mb-4"><Field label="Date"><Input type="date" className="w-44" value={date} max={isoToday()} onChange={(e) => setDate(e.target.value)} /></Field></div>
      <Card>
        {isLoading ? <Skeleton className="m-5 h-40" /> : data?.employees.length === 0 ? <Empty title="No active employees" /> : (
          <div className="divide-y divide-border">
            {data?.employees.map((e) => (
              <div key={e.employee_id} className="flex flex-wrap items-center gap-3 px-4 py-2.5">
                <div className="min-w-48 flex-1"><p className="text-sm font-medium">{e.full_name}</p><p className="text-xs text-muted">{e.employee_no} · {e.designation}</p></div>
                <div className="flex gap-1">
                  {STATUSES.map((st) => (
                    <button key={st.key} disabled={!canMark} title={st.label} onClick={() => upd(e.employee_id, "status", st.key)}
                      className={cn("h-8 min-w-9 rounded-md border border-border px-2 text-xs font-semibold", rows[e.employee_id]?.status === st.key ? st.cls + " border-transparent" : "text-muted hover:bg-surface-2")}>
                      {st.short}
                    </button>
                  ))}
                </div>
                <Input type="time" className="w-28" aria-label="Check in" value={rows[e.employee_id]?.check_in ?? ""} disabled={!canMark} onChange={(ev) => upd(e.employee_id, "check_in", ev.target.value)} />
                <Input type="time" className="w-28" aria-label="Check out" value={rows[e.employee_id]?.check_out ?? ""} disabled={!canMark} onChange={(ev) => upd(e.employee_id, "check_out", ev.target.value)} />
              </div>
            ))}
          </div>
        )}
      </Card>
    </>
  );
}
