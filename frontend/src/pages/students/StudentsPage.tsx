import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FileSpreadsheet, Search, Upload, UserPlus } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Input, PageHeader, Select } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg, useClasses } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import { fmtDate } from "@/lib/utils";

export type StudentRow = {
  id: number; admission_no: string; gr_no: string; full_name: string; father_name: string; gender: string;
  date_of_birth: string; parent_phone: string | null; status: string; admission_date: string;
  class_name: string | null; section_name: string | null; section_id: number | null; roll_no: number | null;
};

const STATUS_TONE: Record<string, "success" | "neutral" | "warning" | "info"> = {
  active: "success", withdrawn: "warning", transferred_out: "warning", graduated: "info", alumni: "info",
};

function ImportDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<{ imported: number; valid_rows: number; errors: { row: number; error: string }[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (dry: boolean) => {
    if (!file) return;
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("dry_run", String(dry));
      const r = await api<typeof result>("/students/import", { form: fd });
      setResult(r);
      if (!dry && r && r.imported) {
        toast.success(`Imported ${r.imported} students`);
        qc.invalidateQueries({ queryKey: ["students"] });
      }
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => { onOpenChange(o); if (!o) { setFile(null); setResult(null); } }} title="Import students from Excel"
      description="All rows are checked first. Nothing is saved unless every row is valid."
      footer={<>
        <Button variant="outline" onClick={() => run(true)} disabled={!file} loading={busy}>Check file</Button>
        <Button onClick={() => run(false)} disabled={!file || (result?.errors.length ?? 0) > 0} loading={busy}>Import</Button>
      </>}>
      <div className="space-y-3 text-sm">
        <Button variant="link" onClick={() => openFile("/students/import-template", { download: "student_import_template.xlsx" })}>
          <FileSpreadsheet /> Download the template
        </Button>
        <Input type="file" accept=".xlsx" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setResult(null); }} />
        {result && (
          result.errors.length ? (
            <div className="max-h-56 overflow-y-auto rounded-lg border border-red-500/30 bg-red-500/5 p-3">
              <p className="mb-2 font-medium text-danger">{result.errors.length} row(s) need fixing:</p>
              <ul className="space-y-1 text-xs">{result.errors.map((e) => <li key={e.row}><b>Row {e.row}:</b> {e.error}</li>)}</ul>
            </div>
          ) : (
            <p className="rounded-lg bg-green-500/10 p-3 text-green-700 dark:text-green-400">
              {result.imported ? `${result.imported} students imported.` : `${result.valid_rows} rows are valid and ready to import.`}
            </p>
          )
        )}
      </div>
    </Dialog>
  );
}

export default function StudentsPage() {
  const { can } = useAuth();
  const { t } = useI18n();
  const nav = useNavigate();
  const { data: classes } = useClasses();
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [classId, setClassId] = useState("");
  const [sectionId, setSectionId] = useState("");
  const [status, setStatus] = useState("active");
  const [page, setPage] = useState(1);
  const [importOpen, setImportOpen] = useState(false);
  const searchRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const id = setTimeout(() => { setDebounced(q); setPage(1); }, 250);
    return () => clearTimeout(id);
  }, [q]);

  const params = new URLSearchParams({ page: String(page), page_size: "25", status, sort: sectionId ? "roll_no" : "name" });
  if (debounced) params.set("q", debounced);
  if (classId) params.set("class_id", classId);
  if (sectionId) params.set("section_id", sectionId);
  const { data, isLoading } = useQuery({
    queryKey: ["students", params.toString()],
    queryFn: () => api<{ items: StudentRow[]; total: number }>(`/students?${params}`),
    placeholderData: (prev) => prev,
  });
  const sections = classes?.find((c) => String(c.id) === classId)?.sections ?? [];

  return (
    <>
      <PageHeader
        title={t("Students")}
        subtitle={data ? `${data.total} ${status === "all" ? "" : status} students` : undefined}
        actions={<>
          {can("students.create") && <Button variant="outline" onClick={() => setImportOpen(true)}><Upload /> Import</Button>}
          {can("students.export") && (
            <Button variant="outline" onClick={() => openFile(`/students/export?${new URLSearchParams({ status, ...(classId && { class_id: classId }), ...(sectionId && { section_id: sectionId }) })}`, { download: "students.xlsx" }).catch((e) => toast.error(errMsg(e)))}>
              <Download /> Export
            </Button>
          )}
          {can("students.create") && <Button asChild><Link to="/students/new"><UserPlus /> {t("New admission")}</Link></Button>}
        </>}
      />
      <div className="mb-4 flex flex-wrap gap-2">
        <div className="relative min-w-60 flex-1">
          <Search className="absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted" />
          <Input ref={searchRef} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name, father, admission/GR no, B-Form, phone…" className="ps-9" />
        </div>
        <Select className="w-40" value={classId} onChange={(e) => { setClassId(e.target.value); setSectionId(""); setPage(1); }} aria-label="Class">
          <option value="">All classes</option>
          {classes?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Select>
        <Select className="w-32" value={sectionId} onChange={(e) => { setSectionId(e.target.value); setPage(1); }} disabled={!classId} aria-label="Section">
          <option value="">All sections</option>
          {sections.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </Select>
        <Select className="w-40" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }} aria-label="Status">
          <option value="active">Active</option>
          <option value="withdrawn">Withdrawn</option>
          <option value="transferred_out">Transferred out</option>
          <option value="graduated">Graduated</option>
          <option value="alumni">Alumni</option>
          <option value="all">All</option>
        </Select>
      </div>
      <DataTable<StudentRow>
        rows={data?.items}
        loading={isLoading}
        rowKey={(r) => r.id}
        total={data?.total}
        page={page}
        onPage={setPage}
        onRowClick={(r) => nav(`/students/${r.id}`)}
        columns={[
          { key: "adm", header: "Adm. No", cell: (r) => <span className="num text-xs">{r.admission_no}</span>, sortValue: (r) => r.admission_no },
          { key: "name", header: t("Name"), cell: (r) => <div><p className="font-medium">{r.full_name}</p><p className="text-xs text-muted">GR {r.gr_no}</p></div>, sortValue: (r) => r.full_name },
          { key: "father", header: t("Father name"), cell: (r) => r.father_name, sortValue: (r) => r.father_name },
          { key: "class", header: t("Class"), cell: (r) => (r.class_name ? `${r.class_name} - ${r.section_name}` : "—"), sortValue: (r) => r.class_name },
          { key: "roll", header: t("Roll"), cell: (r) => r.roll_no ?? "—", align: "center", sortValue: (r) => r.roll_no },
          { key: "phone", header: "Parent phone", cell: (r) => <span className="num">{r.parent_phone ?? "—"}</span> },
          { key: "adm_date", header: "Admitted", cell: (r) => <span className="num">{fmtDate(r.admission_date)}</span>, sortValue: (r) => r.admission_date },
          { key: "status", header: t("Status"), cell: (r) => <Badge tone={STATUS_TONE[r.status] ?? "neutral"}>{r.status.replace("_", " ")}</Badge> },
        ]}
      />
      <ImportDialog open={importOpen} onOpenChange={setImportOpen} />
    </>
  );
}
