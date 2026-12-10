import * as Tabs from "@radix-ui/react-tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Printer } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { TimetableGrid } from "@/components/timetable/TimetableGrid";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle, Empty, PageHeader, Select, Skeleton } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg, useSectionOptions } from "@/lib/hooks";
import { useEmployees, useRooms, useTimetableSettings, type BellT, type EntryT } from "@/lib/staff";
import { fmtDate } from "@/lib/utils";
import { tabCls } from "@/pages/exams/ExamDetailPage";
import { AllocationTab } from "./AllocationTab";
import { CellDialog } from "./CellDialog";
import { SetupTab } from "./SetupTab";
import { SubstitutionsTab } from "./SubstitutionsTab";

type Mine = { employee: { id: number; full_name: string } | null; bell: BellT[]; working_days: number[]; entries: EntryT[];
  substitutions: { date: string; period: string; time: string; section: string; subject: string }[] };

export default function TimetablePage() {
  const { can } = useAuth();
  const mine = useQuery({ queryKey: ["tt-mine"], queryFn: () => api<Mine>("/timetable/mine") });
  const edit = can("timetable.edit");
  const tabs = [...(mine.data?.employee ? ["mine"] : []), "view", ...(edit ? ["allocation", "substitutions", "setup"] : [])];
  if (mine.isLoading) return <Skeleton className="h-64" />;
  return (
    <>
      <PageHeader title="Timetable" subtitle="Weekly class, teacher and room timetables. Teacher and room double-booking is never allowed." />
      <Tabs.Root defaultValue={tabs[0]}>
        <Tabs.List className="mb-4 flex gap-1 overflow-x-auto border-b border-border">
          {tabs.map((t) => <Tabs.Trigger key={t} value={t} className={tabCls}>{{ mine: "My timetable", view: "Timetables", allocation: "Allocation & generation", substitutions: "Substitutions", setup: "Bell schedule & rooms" }[t]}</Tabs.Trigger>)}
        </Tabs.List>
        {mine.data?.employee && <Tabs.Content value="mine"><MyTimetable data={mine.data} /></Tabs.Content>}
        <Tabs.Content value="view"><ViewTab /></Tabs.Content>
        {edit && <>
          <Tabs.Content value="allocation"><AllocationTab /></Tabs.Content>
          <Tabs.Content value="substitutions"><SubstitutionsTab /></Tabs.Content>
          <Tabs.Content value="setup"><SetupTab /></Tabs.Content>
        </>}
      </Tabs.Root>
    </>
  );
}

function MyTimetable({ data }: { data: Mine }) {
  const { can } = useAuth();
  return (
    <div className="grid gap-4">
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted">{data.employee!.full_name} · {data.entries.length} periods a week</p>
        {can("timetable.print") && <Button variant="outline" onClick={() => openFile(`/timetable/pdf?kind=teacher&ids=${data.employee!.id}`).catch((e) => toast.error(errMsg(e)))}><Printer /> Print</Button>}
      </div>
      {data.entries.length ? <TimetableGrid bell={data.bell} days={data.working_days} entries={data.entries} mode="teacher" />
        : <Card><Empty title="No periods assigned to you yet" /></Card>}
      {data.substitutions.length > 0 && (
        <Card>
          <CardHeader><CardTitle>Substitution duties</CardTitle></CardHeader>
          <CardContent>
            <ul className="grid gap-1 text-sm">
              {data.substitutions.map((s, i) => <li key={i}><span className="num">{fmtDate(s.date)}</span> · {s.period} ({s.time}) · {s.section} · {s.subject}</li>)}
            </ul>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function ViewTab() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const initialMode = params.get("teacher") ? "teacher" : params.get("room") ? "room" : "class";
  const [mode, setMode] = useState<"class" | "teacher" | "room">(initialMode);
  const [sel, setSel] = useState<string>(params.get("teacher") ?? params.get("room") ?? params.get("section") ?? "");
  const sections = useSectionOptions();
  const emps = useEmployees(mode === "teacher");
  const rooms = useRooms(mode === "room");
  const settings = useTimetableSettings();
  const key = mode === "class" ? "section_id" : mode === "teacher" ? "employee_id" : "room_id";
  const grid = useQuery({
    queryKey: ["tt-grid", mode, sel],
    queryFn: () => api<{ bell: BellT[]; working_days: number[]; entries: EntryT[] }>(`/timetable/grid?${key}=${sel}`),
    enabled: !!sel,
  });
  const [cell, setCell] = useState<{ weekday: number; slot: BellT; entry?: EntryT } | null>(null);
  const options = mode === "class" ? sections.options.map((o) => ({ id: o.id, label: o.label }))
    : mode === "teacher" ? (emps.data ?? []).filter((e) => e.employee_type === "teaching").map((e) => ({ id: e.id, label: e.full_name }))
    : (rooms.data ?? []).filter((r) => r.is_active).map((r) => ({ id: r.id, label: r.name }));
  const pick = (m: typeof mode, v: string) => {
    setMode(m); setSel(v);
    setParams(v ? { [m === "class" ? "section" : m]: v } : {}, { replace: true });
  };
  const editable = can("timetable.edit") && mode === "class";
  const printAll = () => openFile(`/timetable/pdf?kind=${mode}`).catch((e) => toast.error(errMsg(e)));
  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex rounded-lg border border-border p-0.5" role="group" aria-label="View by">
          {(can("employees.view") ? (["class", "teacher", "room"] as const) : (["class", "room"] as const)).map((m) => (
            <button key={m} type="button" aria-pressed={mode === m} onClick={() => pick(m, "")}
              className={`rounded-md px-3 py-1 text-sm ${mode === m ? "bg-primary text-primary-fg" : "text-muted hover:bg-surface-2"}`}>
              {m === "class" ? "Class" : m === "teacher" ? "Teacher" : "Room"}
            </button>
          ))}
        </div>
        <Select className="w-64" value={sel} onChange={(e) => pick(mode, e.target.value)} aria-label={`Choose ${mode}`}>
          <option value="">Choose {mode === "class" ? "a class" : mode === "teacher" ? "a teacher" : "a room"}…</option>
          {options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
        </Select>
        {can("timetable.print") && (
          <div className="ml-auto flex gap-2">
            {sel && <Button variant="outline" onClick={() => openFile(`/timetable/pdf?kind=${mode}&ids=${sel}`).catch((e) => toast.error(errMsg(e)))}><Printer /> Print</Button>}
            <Button variant="outline" onClick={printAll}><Printer /> Print all {mode === "class" ? "classes" : mode === "teacher" ? "teachers" : "rooms"}</Button>
          </div>
        )}
      </div>
      {!sel ? <Card><Empty title="Choose what to show" hint="Pick a class, a teacher or a room to see its weekly timetable." /></Card>
        : grid.isLoading || !grid.data ? <Skeleton className="h-72" />
        : (
          <>
            <TimetableGrid bell={grid.data.bell} days={grid.data.working_days} entries={grid.data.entries} mode={mode}
              onCell={editable ? (weekday, slot, entry) => setCell({ weekday, slot, entry }) : undefined} />
            <p className="text-xs text-muted">
              {grid.data.entries.length} periods a week{editable && " · click a period to change it; periods changed by hand are locked and kept when the timetable is generated again."}
            </p>
          </>
        )}
      {cell && settings.data && (
        <CellDialog sectionId={Number(sel)} weekday={cell.weekday} slot={cell.slot} entry={cell.entry}
          onClose={() => setCell(null)} onDone={() => { qc.invalidateQueries({ queryKey: ["tt-grid"] }); qc.invalidateQueries({ queryKey: ["tt-overview"] }); }} />
      )}
    </div>
  );
}
