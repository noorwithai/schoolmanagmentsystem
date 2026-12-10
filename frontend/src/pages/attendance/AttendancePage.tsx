import * as Tabs from "@radix-ui/react-tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCheck, Printer, Save } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, Empty, Field, Input, PageHeader, Select, Skeleton, Textarea } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg, useSectionOptions } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import { cn, isoToday, titleCase } from "@/lib/utils";

export const STATUSES = [
  { key: "present", short: "P", label: "Present", cls: "bg-green-600 text-white" },
  { key: "absent", short: "A", label: "Absent", cls: "bg-red-600 text-white" },
  { key: "late", short: "Lt", label: "Late", cls: "bg-amber-500 text-white" },
  { key: "leave", short: "L", label: "Leave", cls: "bg-sky-600 text-white" },
  { key: "half_day", short: "H", label: "Half day", cls: "bg-violet-600 text-white" },
  { key: "holiday", short: "Hol", label: "Holiday", cls: "bg-slate-500 text-white" },
] as const;
const CODE = Object.fromEntries(STATUSES.map((s) => [s.key, s]));

const tabCls = "border-b-2 border-transparent px-3 py-2 text-sm text-muted data-[state=active]:border-primary data-[state=active]:font-medium data-[state=active]:text-primary";

export default function AttendancePage() {
  const { can } = useAuth();
  const { t } = useI18n();
  const [params, setParams] = useSearchParams();
  return (
    <>
      <PageHeader title={t("Attendance")} subtitle="Daily marking, monthly registers and corrections" />
      <Tabs.Root value={params.get("tab") ?? "daily"} onValueChange={(v) => setParams({ tab: v })}>
        <Tabs.List className="mb-4 flex gap-1 border-b border-border">
          <Tabs.Trigger value="daily" className={tabCls}>Daily attendance</Tabs.Trigger>
          <Tabs.Trigger value="monthly" className={tabCls}>Monthly register</Tabs.Trigger>
          <Tabs.Trigger value="summary" className={tabCls}>Class summary</Tabs.Trigger>
          <Tabs.Trigger value="corrections" className={tabCls}>Corrections</Tabs.Trigger>
        </Tabs.List>
        <Tabs.Content value="daily"><Daily canMark={can("attendance.create")} /></Tabs.Content>
        <Tabs.Content value="monthly"><Monthly /></Tabs.Content>
        <Tabs.Content value="summary"><Summary /></Tabs.Content>
        <Tabs.Content value="corrections"><Corrections /></Tabs.Content>
      </Tabs.Root>
    </>
  );
}

type DayRow = { student_id: number; roll_no: number | null; full_name: string; father_name: string; status: string | null; remarks: string | null; attendance_id: number | null };

function Daily({ canMark }: { canMark: boolean }) {
  const { t } = useI18n();
  const { can } = useAuth();
  const qc = useQueryClient();
  const { options, isLoading: secLoading } = useSectionOptions();
  const [section, setSection] = useState("");
  const [date, setDate] = useState(isoToday());
  const [marks, setMarks] = useState<Record<number, string>>({});
  const [notify, setNotify] = useState(true);
  const [saving, setSaving] = useState(false);
  const [correction, setCorrection] = useState<DayRow | null>(null);
  useEffect(() => { if (!section && options[0]) setSection(String(options[0].id)); }, [options, section]);
  const { data, isLoading } = useQuery({
    queryKey: ["attendance-day", section, date],
    queryFn: () => api<{ section: string; is_marked: boolean; holiday: string | null; is_sunday: boolean; students: DayRow[] }>(`/attendance/students?section_id=${section}&date=${date}`),
    enabled: !!section,
  });
  useEffect(() => {
    if (data) setMarks(Object.fromEntries(data.students.map((s) => [s.student_id, s.status ?? ""])));
  }, [data]);
  const isPast = date < isoToday();
  const locked = isPast && data?.is_marked && !can("attendance.approve");
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    Object.values(marks).forEach((v) => v && (c[v] = (c[v] ?? 0) + 1));
    return c;
  }, [marks]);
  const unmarked = data ? data.students.filter((s) => !marks[s.student_id]).length : 0;

  const save = async () => {
    if (!data) return;
    const records = data.students.filter((s) => marks[s.student_id]).map((s) => ({ student_id: s.student_id, status: marks[s.student_id] }));
    if (!records.length) return toast.error("Mark at least one student");
    setSaving(true);
    try {
      const r = await api<any>("/attendance/students", { body: { section_id: Number(section), date, records, notify_parents: notify } });
      toast.success(`Saved · ${r.created} new, ${r.updated} changed${r.alerts_queued ? ` · ${r.alerts_queued} parent alerts queued` : ""}`);
      qc.invalidateQueries({ queryKey: ["attendance-day", section, date] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.invalidateQueries({ queryKey: ["notifications"] });
    } catch (e) { toast.error(errMsg(e)); } finally { setSaving(false); }
  };

  return (
    <>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <Field label={`${t("Class")} / ${t("Section")}`}>
          <Select className="w-52" value={section} onChange={(e) => setSection(e.target.value)} disabled={secLoading}>
            {options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
          </Select>
        </Field>
        <Field label="Date"><Input type="date" className="w-44" value={date} max={isoToday()} onChange={(e) => setDate(e.target.value)} /></Field>
        {canMark && !locked && (
          <div className="ms-auto flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-2 text-sm text-muted">
              <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={notify} onChange={(e) => setNotify(e.target.checked)} /> Alert parents of absentees
            </label>
            <Button variant="outline" onClick={() => setMarks(Object.fromEntries((data?.students ?? []).map((s) => [s.student_id, "present"])))}><CheckCheck /> {t("Mark all present")}</Button>
            <Button onClick={save} loading={saving}><Save /> {t("Save attendance")}</Button>
          </div>
        )}
      </div>
      {options.length === 0 && !secLoading && <Empty title="No sections assigned to you" hint="Ask an administrator to assign you as class or subject teacher." />}
      {(data?.holiday || data?.is_sunday) && (
        <p className="mb-3 rounded-lg bg-amber-500/10 px-3 py-2 text-sm text-amber-700 dark:text-amber-400">
          {data.holiday ? `Holiday: ${data.holiday}` : "This date is a Sunday."} You can still mark attendance if the school was open.
        </p>
      )}
      {locked && <p className="mb-3 rounded-lg bg-sky-500/10 px-3 py-2 text-sm text-sky-700 dark:text-sky-400">Attendance for past dates is locked. Use “Request correction” on a student to change it; an approver will review it.</p>}
      {data && (
        <div className="mb-3 flex flex-wrap gap-2 text-xs">
          {STATUSES.map((s) => <Badge key={s.key} tone="neutral"><span className={cn("rounded px-1 font-semibold", s.cls)}>{s.short}</span> {t(s.label)}: <span className="num">{counts[s.key] ?? 0}</span></Badge>)}
          <Badge tone={unmarked ? "warning" : "success"}>Unmarked: <span className="num">{unmarked}</span></Badge>
        </div>
      )}
      <Card>
        {isLoading ? <CardContent className="pt-5"><Skeleton className="h-48" /></CardContent> : (
          <div className="divide-y divide-border">
            {data?.students.length === 0 && <Empty title="No students in this section" />}
            {data?.students.map((s) => (
              <div key={s.student_id} className="flex flex-wrap items-center gap-3 px-4 py-2.5">
                <span className="num w-8 text-sm text-muted">{s.roll_no}</span>
                <div className="min-w-40 flex-1">
                  <p className="text-sm font-medium">{s.full_name}</p>
                  <p className="text-xs text-muted">{s.father_name}</p>
                </div>
                <div className="flex gap-1" role="radiogroup" aria-label={`Attendance for ${s.full_name}`}>
                  {STATUSES.map((st) => (
                    <button key={st.key} role="radio" aria-checked={marks[s.student_id] === st.key} title={t(st.label)}
                      disabled={!canMark || !!locked}
                      onClick={() => setMarks((m) => ({ ...m, [s.student_id]: st.key }))}
                      className={cn("h-8 min-w-9 rounded-md border border-border px-2 text-xs font-semibold transition-colors disabled:cursor-not-allowed",
                        marks[s.student_id] === st.key ? st.cls + " border-transparent" : "bg-surface text-muted hover:bg-surface-2")}>
                      {st.short}
                    </button>
                  ))}
                </div>
                {locked && s.attendance_id && can("attendance.edit") && (
                  <Button size="sm" variant="ghost" onClick={() => setCorrection(s)}>Request correction</Button>
                )}
              </div>
            ))}
          </div>
        )}
      </Card>
      {correction && <CorrectionDialog row={correction} onClose={() => setCorrection(null)} />}
    </>
  );
}

function CorrectionDialog({ row, onClose }: { row: DayRow; onClose: () => void }) {
  const [status, setStatus] = useState("present");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open onOpenChange={onClose} title={`Correct attendance — ${row.full_name}`} description={`Currently marked: ${row.status}`} size="sm"
      footer={<Button loading={busy} disabled={reason.trim().length < 3} onClick={async () => {
        setBusy(true);
        try { await api("/attendance/corrections", { body: { kind: "student", attendance_id: row.attendance_id, new_status: status, reason } }); toast.success("Correction submitted for approval"); onClose(); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Submit</Button>}>
      <div className="grid gap-3">
        <Field label="Correct status"><Select value={status} onChange={(e) => setStatus(e.target.value)}>{STATUSES.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}</Select></Field>
        <Field label="Reason" required><Textarea value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
      </div>
    </Dialog>
  );
}

function Monthly() {
  const { options } = useSectionOptions();
  const { can } = useAuth();
  const now = new Date();
  const [section, setSection] = useState("");
  const [ym, setYm] = useState(isoToday().slice(0, 7));
  const [range, setRange] = useState({ from: 1, to: 31 });
  useEffect(() => { if (!section && options[0]) setSection(String(options[0].id)); }, [options, section]);
  const [y, m] = ym.split("-").map(Number);
  const { data, isLoading } = useQuery({
    queryKey: ["attendance-month", section, ym],
    queryFn: () => api<any>(`/attendance/students/monthly?section_id=${section}&year=${y}&month=${m}`),
    enabled: !!section,
  });
  const days = data ? Array.from({ length: data.days_in_month }, (_, i) => i + 1) : [];
  const print = (blank: boolean) =>
    openFile(`/attendance/students/register.pdf?section_id=${section}&year=${y}&month=${m}&from_day=${range.from}&to_day=${range.to}&blank=${blank}`).catch((e) => toast.error(errMsg(e)));
  return (
    <>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <Field label="Section"><Select className="w-52" value={section} onChange={(e) => setSection(e.target.value)}>{options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</Select></Field>
        <Field label="Month"><Input type="month" className="w-44" value={ym} max={`${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`} onChange={(e) => setYm(e.target.value)} /></Field>
        <Field label="Print days from"><Input type="number" className="w-20" min={1} max={31} value={range.from} onChange={(e) => setRange({ ...range, from: Number(e.target.value) })} /></Field>
        <Field label="to"><Input type="number" className="w-20" min={1} max={31} value={range.to} onChange={(e) => setRange({ ...range, to: Number(e.target.value) })} /></Field>
        {can("attendance.print") && <div className="ms-auto flex gap-2">
          <Button variant="outline" onClick={() => print(true)}><Printer /> Blank register</Button>
          <Button onClick={() => print(false)}><Printer /> Print register (A4 landscape)</Button>
        </div>}
      </div>
      {isLoading ? <Skeleton className="h-64" /> : data && (
        <Card className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="bg-surface-2/70 text-muted">
              <tr>
                <th className="sticky start-0 bg-surface-2 px-2 py-2 text-start">Roll</th>
                <th className="sticky start-10 bg-surface-2 px-2 py-2 text-start">Name</th>
                {days.map((d) => <th key={d} className={cn("num w-7 px-0.5 py-2 text-center", (data.sundays.includes(d) || data.holidays[d]) && "bg-surface-2")}>{d}</th>)}
                <th className="px-2">P</th><th className="px-2">A</th><th className="px-2">L</th><th className="px-2">%</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {data.students.map((s: any) => (
                <tr key={s.student_id}>
                  <td className="num sticky start-0 bg-surface px-2 py-1.5">{s.roll_no}</td>
                  <td className="sticky start-10 whitespace-nowrap bg-surface px-2">{s.full_name}</td>
                  {days.map((d) => {
                    const st = s.days[d];
                    return <td key={d} className={cn("text-center", (data.sundays.includes(d) || data.holidays[d]) && "bg-surface-2/60")}>
                      {st && <span className={cn("inline-block min-w-5 rounded px-0.5 text-[10px] font-semibold", CODE[st]?.cls)}>{CODE[st]?.short}</span>}
                    </td>;
                  })}
                  <td className="num px-2 text-center">{s.totals.present + s.totals.late}</td>
                  <td className="num px-2 text-center">{s.totals.absent}</td>
                  <td className="num px-2 text-center">{s.totals.leave}</td>
                  <td className="num px-2 text-center font-semibold">{s.percentage ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </>
  );
}

function Summary() {
  const [date, setDate] = useState(isoToday());
  const { data, isLoading } = useQuery({ queryKey: ["attendance-summary", date], queryFn: () => api<any[]>(`/attendance/students/summary?date=${date}`) });
  return (
    <>
      <div className="mb-4"><Field label="Date"><Input type="date" className="w-44" value={date} max={isoToday()} onChange={(e) => setDate(e.target.value)} /></Field></div>
      {isLoading ? <Skeleton className="h-48" /> : (
        <Card className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-surface-2/70 text-xs text-muted"><tr>{["Section", "Strength", "Marked", "Present", "Late", "Absent", "Leave", "Half day"].map((h) => <th key={h} className="px-4 py-2 text-start font-medium">{h}</th>)}</tr></thead>
            <tbody className="divide-y divide-border">
              {data?.map((r) => (
                <tr key={r.section_id}>
                  <td className="px-4 py-2 font-medium">{r.label}</td><td className="num px-4">{r.strength}</td>
                  <td className="px-4">{r.marked === 0 ? <Badge tone="warning">Not marked</Badge> : <span className="num">{r.marked}</span>}</td>
                  <td className="num px-4">{r.present}</td><td className="num px-4">{r.late}</td><td className="num px-4 text-danger">{r.absent}</td><td className="num px-4">{r.leave}</td><td className="num px-4">{r.half_day}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </>
  );
}

function Corrections() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const [status, setStatus] = useState("pending");
  const { data, isLoading } = useQuery({ queryKey: ["corrections", status], queryFn: () => api<any[]>(`/attendance/corrections?status=${status}`) });
  const review = async (id: number, approve: boolean) => {
    try { await api(`/attendance/corrections/${id}/review`, { body: { approve } }); toast.success(approve ? "Approved" : "Rejected"); qc.invalidateQueries({ queryKey: ["corrections"] }); qc.invalidateQueries({ queryKey: ["notifications"] }); }
    catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <>
      <div className="mb-4"><Select className="w-40" value={status} onChange={(e) => setStatus(e.target.value)}>
        <option value="pending">Pending</option><option value="approved">Approved</option><option value="rejected">Rejected</option><option value="all">All</option>
      </Select></div>
      {isLoading ? <Skeleton className="h-32" /> : data?.length === 0 ? <Empty title="No correction requests" /> : (
        <Card className="divide-y divide-border">
          {data?.map((c) => (
            <div key={c.id} className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm">
              <div className="flex-1">
                <p className="font-medium">{c.name} <span className="num text-xs text-muted">· {c.date}</span></p>
                <p className="text-xs text-muted">{titleCase(c.old_status)} → <b>{titleCase(c.new_status)}</b> · {c.reason}</p>
              </div>
              <Badge tone={c.status === "pending" ? "warning" : c.status === "approved" ? "success" : "danger"}>{c.status}</Badge>
              {c.status === "pending" && can("attendance.approve") && <>
                <Button size="sm" variant="outline" onClick={() => review(c.id, false)}>Reject</Button>
                <Button size="sm" onClick={() => review(c.id, true)}>Approve</Button>
              </>}
            </div>
          ))}
        </Card>
      )}
    </>
  );
}
