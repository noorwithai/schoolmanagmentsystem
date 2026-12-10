import * as Tabs from "@radix-ui/react-tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Printer, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, CardHeader, CardTitle, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg, useSectionOptions } from "@/lib/hooks";
import { addDays, CATEGORIES, useEmployees } from "@/lib/staff";
import { fmtDate, isoToday } from "@/lib/utils";
import { tabCls } from "@/pages/exams/ExamDetailPage";
import { ChecklistsTab, InspectionDialog, type Template } from "./InspectionForms";
import { ObservationsTab } from "./ObservationsTab";

export default function InspectionPage() {
  const { can } = useAuth();
  const full = can("inspection.view");
  const tabs = [...(full ? ["records"] : []), "students", "sheets", ...(full && can("employees.view") ? ["performance"] : []), ...(full ? ["checklists"] : [])];
  return (
    <>
      <PageHeader title="Inspection & monitoring" subtitle="Classroom and teacher inspections, student checks and printable weekly and monthly monitoring sheets." />
      <Tabs.Root defaultValue={tabs[0]}>
        <Tabs.List className="mb-4 flex gap-1 overflow-x-auto border-b border-border">
          {tabs.map((t) => <Tabs.Trigger key={t} value={t} className={tabCls}>{{ records: "Inspections", students: "Student checks", sheets: "Printable sheets", performance: "Teacher performance", checklists: "Checklists" }[t]}</Tabs.Trigger>)}
        </Tabs.List>
        {full && <Tabs.Content value="records"><RecordsTab /></Tabs.Content>}
        <Tabs.Content value="students"><ObservationsTab /></Tabs.Content>
        <Tabs.Content value="sheets"><SheetsTab /></Tabs.Content>
        {full && can("employees.view") && <Tabs.Content value="performance"><PerformanceTab /></Tabs.Content>}
        {full && <Tabs.Content value="checklists"><ChecklistsTab /></Tabs.Content>}
      </Tabs.Root>
    </>
  );
}

function useTemplates(enabled = true) {
  return useQuery({ queryKey: ["insp-templates"], queryFn: () => api<Template[]>("/inspection/templates"), enabled });
}

function RecordsTab() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const tpls = useTemplates();
  const emps = useEmployees(can("employees.view"));
  const [tpl, setTpl] = useState("");
  const [emp, setEmp] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<{ id?: number; template: Template } | null>(null);
  const [del, setDel] = useState<any>(null);
  const list = useQuery({
    queryKey: ["inspections", tpl, emp, page],
    queryFn: () => api<{ items: any[]; total: number }>(`/inspection/records?page=${page}&page_size=25${tpl ? `&template_id=${tpl}` : ""}${emp ? `&employee_id=${emp}` : ""}`),
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["inspections"] });
  const active = (tpls.data ?? []).filter((t) => t.is_active);
  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Select className="w-56" value={tpl} onChange={(e) => { setTpl(e.target.value); setPage(1); }} aria-label="Checklist"><option value="">All checklists</option>{tpls.data?.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</Select>
        {emps.data && <Select className="w-56" value={emp} onChange={(e) => { setEmp(e.target.value); setPage(1); }} aria-label="Teacher"><option value="">All teachers</option>{emps.data.filter((e) => e.employee_type === "teaching").map((e) => <option key={e.id} value={e.id}>{e.full_name}</option>)}</Select>}
        {can("inspection.create") && (
          <div className="ml-auto flex flex-wrap gap-2">
            {active.map((t) => <Button key={t.id} variant={t.frequency === "daily" ? "default" : "outline"} onClick={() => setOpen({ template: t })}><Plus /> {t.name}</Button>)}
          </div>
        )}
      </div>
      <DataTable rows={list.data?.items} loading={list.isLoading} rowKey={(r) => r.id} total={list.data?.total} page={page} onPage={setPage} pageSize={25}
        empty="No inspections recorded" onRowClick={(r) => { const t = tpls.data?.find((x) => x.id === r.template_id); if (t) setOpen({ id: r.id, template: t }); }}
        columns={[
          { key: "d", header: "Date", cell: (r) => <span className="num">{fmtDate(r.inspection_date)}</span>, sortValue: (r) => r.inspection_date },
          { key: "t", header: "Checklist", cell: (r) => <>{r.template}<Badge className="ml-1.5">{r.frequency}</Badge></> },
          { key: "w", header: "Teacher / class", cell: (r) => <div><p>{r.teacher ?? "—"}</p><p className="text-xs text-muted">{[r.section, r.subject].filter(Boolean).join(" · ")}</p></div> },
          { key: "p", header: "Score", align: "right", cell: (r) => <Badge tone={Number(r.percent) >= 80 ? "success" : Number(r.percent) >= 60 ? "warning" : "danger"}>{Number(r.percent)}%</Badge>, sortValue: (r) => Number(r.percent) },
          { key: "i", header: "Inspected by", cell: (r) => r.inspector },
          { key: "a", header: "", align: "right", cell: (r) => (
            <div className="flex justify-end gap-1" onClick={(e) => e.stopPropagation()}>
              {can("inspection.print") && <Button size="icon-sm" variant="ghost" aria-label="Print report" onClick={() => openFile(`/inspection/records/${r.id}/pdf`).catch((e) => toast.error(errMsg(e)))}><Printer /></Button>}
              {can("inspection.delete") && <Button size="icon-sm" variant="ghost" aria-label="Delete" onClick={() => setDel(r)}><Trash2 className="text-danger" /></Button>}
            </div>) },
        ]} />
      {open && <InspectionDialog template={open.template} recordId={open.id} onClose={() => setOpen(null)} onDone={refresh} />}
      <ConfirmDialog open={!!del} onOpenChange={(o) => !o && setDel(null)} danger title="Delete inspection" confirmLabel="Delete"
        message={del && `Delete the ${del.template} of ${fmtDate(del.inspection_date)}?`}
        onConfirm={async () => {
          try { await api(`/inspection/records/${del.id}`, { method: "DELETE" }); toast.success("Deleted"); refresh(); }
          catch (e) { toast.error(errMsg(e)); throw e; }
        }} />
    </div>
  );
}

function SheetsTab() {
  const { can } = useAuth();
  const sections = useSectionOptions();
  const tpls = useTemplates(can("inspection.view"));
  const emps = useEmployees(can("employees.view"));
  const [s, setS] = useState({ section_id: "", category: "notebook", mode: "week", start: isoToday(), columns: 6, filled: false, min_rows: 20 });
  const [c, setC] = useState({ template_id: "", employee_id: "", section_id: "", mode: "week", start: isoToday(), columns: 6 });
  const studentSheet = () => openFile(`/inspection/sheets/students?section_id=${s.section_id}&category=${s.category}&mode=${s.mode}&start=${s.start}&columns=${s.columns}&filled=${s.filled}&min_rows=${s.min_rows}`).catch((e) => toast.error(errMsg(e)));
  const checklistSheet = () => openFile(`/inspection/sheets/checklist?template_id=${c.template_id}&mode=${c.mode}&start=${c.start}&columns=${c.columns}${c.employee_id ? `&employee_id=${c.employee_id}` : ""}${c.section_id ? `&section_id=${c.section_id}` : ""}`).catch((e) => toast.error(errMsg(e)));
  const modeFields = (v: { mode: string; start: string; columns: number }, set: (p: Partial<typeof v>) => void) => (
    <>
      <Field label="Columns"><Select value={v.mode} onChange={(e) => set({ mode: e.target.value })}><option value="week">One school week</option><option value="month">A whole month</option><option value="custom">Chosen number of days</option></Select></Field>
      <Field label={v.mode === "month" ? "Any date in the month" : v.mode === "week" ? "Any date in the week" : "First date"}><Input type="date" value={v.start} onChange={(e) => set({ start: e.target.value })} /></Field>
      {v.mode === "custom" && <Field label="Number of date columns" hint="Working days, 1 to 31"><Input type="number" min={1} max={31} value={v.columns} onChange={(e) => set({ columns: Math.min(31, Math.max(1, Number(e.target.value))) })} /></Field>}
    </>
  );
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader><CardTitle>Student monitoring sheet</CardTitle></CardHeader>
        <CardContent className="grid gap-3 sm:grid-cols-2">
          <p className="text-xs text-muted sm:col-span-2">Landscape sheet with at least 20 student rows, a column for each date, a remarks column and signature areas for the class teacher, inspector and principal.</p>
          <Field label="Class" required><Select value={s.section_id} onChange={(e) => setS({ ...s, section_id: e.target.value })}><option value="">Choose…</option>{sections.options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</Select></Field>
          <Field label="What is checked"><Select value={s.category} onChange={(e) => setS({ ...s, category: e.target.value })}>{CATEGORIES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
          {modeFields(s, (p) => setS({ ...s, ...p }))}
          <Field label="Rows at least" hint="20 or more"><Input type="number" min={20} max={80} value={s.min_rows} onChange={(e) => setS({ ...s, min_rows: Number(e.target.value) })} /></Field>
          <label className="flex items-center gap-2 self-end pb-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={s.filled} onChange={(e) => setS({ ...s, filled: e.target.checked })} /> Fill in recorded checks</label>
          <div className="sm:col-span-2"><Button disabled={!s.section_id || s.min_rows < 20} onClick={studentSheet}><Printer /> Print sheet</Button></div>
        </CardContent>
      </Card>
      {can("inspection.print") && (
        <Card>
          <CardHeader><CardTitle>Inspection checklist sheet</CardTitle></CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-2">
            <p className="text-xs text-muted sm:col-span-2">Checklist items down the side and a column per date (per week for weekly checklists, per month for monthly ones), for filling in by hand.</p>
            <Field label="Checklist" required className="sm:col-span-2"><Select value={c.template_id} onChange={(e) => setC({ ...c, template_id: e.target.value })}><option value="">Choose…</option>{tpls.data?.map((t) => <option key={t.id} value={t.id}>{t.name} ({t.frequency})</option>)}</Select></Field>
            {emps.data && <Field label="Teacher"><Select value={c.employee_id} onChange={(e) => setC({ ...c, employee_id: e.target.value })}><option value="">Leave blank</option>{emps.data.filter((e) => e.employee_type === "teaching").map((e) => <option key={e.id} value={e.id}>{e.full_name}</option>)}</Select></Field>}
            <Field label="Class"><Select value={c.section_id} onChange={(e) => setC({ ...c, section_id: e.target.value })}><option value="">Leave blank</option>{sections.options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</Select></Field>
            {modeFields(c, (p) => setC({ ...c, ...p }))}
            <div className="sm:col-span-2"><Button disabled={!c.template_id} onClick={checklistSheet}><Printer /> Print sheet</Button></div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function PerformanceTab() {
  const { can } = useAuth();
  const [from, setFrom] = useState(addDays(isoToday(), -29));
  const [to, setTo] = useState(isoToday());
  const q = useQuery({ queryKey: ["performance", from, to], queryFn: () => api<any[]>(`/inspection/performance?date_from=${from}&date_to=${to}`), enabled: from <= to });
  const pct = (v: number | null) => (v == null ? <span className="text-muted">—</span> : <span className="num">{v}%</span>);
  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-end gap-2">
        <Field label="From"><Input type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} /></Field>
        <Field label="To"><Input type="date" value={to} min={from} onChange={(e) => setTo(e.target.value)} /></Field>
        {can("inspection.print") && <Button variant="outline" className="ml-auto" onClick={() => openFile(`/inspection/performance/pdf?date_from=${from}&date_to=${to}`).catch((e) => toast.error(errMsg(e)))}><Printer /> Print report</Button>}
      </div>
      <DataTable rows={q.data} loading={q.isLoading} rowKey={(r) => r.employee_id} empty="No teaching staff"
        columns={[
          { key: "n", header: "Teacher", cell: (r) => <div><p className="font-medium">{r.name}</p><p className="text-xs text-muted">{r.designation}</p></div>, sortValue: (r) => r.name },
          { key: "i", header: "Inspections", align: "right", cell: (r) => <span className="num">{r.inspections}</span>, sortValue: (r) => r.inspections },
          { key: "a", header: "Inspection avg", align: "right", cell: (r) => pct(r.inspection_avg), sortValue: (r) => r.inspection_avg ?? -1 },
          { key: "s", header: "Syllabus", align: "right", cell: (r) => pct(r.syllabus_avg), sortValue: (r) => r.syllabus_avg ?? -1 },
          { key: "p", header: "Punctuality", align: "right", cell: (r) => pct(r.punctuality), sortValue: (r) => r.punctuality ?? -1 },
          { key: "l", header: "Late / absent / leave", align: "right", cell: (r) => <span className="num">{r.late} / {r.absent} / {r.leave}</span> },
          { key: "e", header: "Evaluation", align: "right", cell: (r) => pct(r.evaluation), sortValue: (r) => r.evaluation ?? -1 },
          { key: "h", header: "Homework given", align: "right", cell: (r) => <span className="num">{r.homework_given}</span>, sortValue: (r) => r.homework_given },
        ]} />
      <p className="text-xs text-muted">Punctuality = on-time days ÷ (on-time + late days) from staff attendance. Syllabus is the average of syllabus items scored in inspections. Evaluation is the latest in the period.</p>
    </div>
  );
}
