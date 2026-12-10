import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FileBadge, IdCard, Pencil, UserPlus } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { IssueCertificateDialog } from "@/components/documents/IssueCertificateDialog";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import { fmtDate, isoToday, money } from "@/lib/utils";

type Emp = Record<string, any>;
const EMPTY: Emp = { full_name: "", father_name: "", cnic: "", gender: "female", date_of_birth: "", phone: "", email: "", address: "", designation: "Teacher", department: "", employee_type: "teaching", qualification: "", experience_years: 0, joining_date: isoToday(), basic_salary: "0", status: "active", leaving_date: "" };

export default function StaffPage() {
  const { can, me } = useAuth();
  const { t } = useI18n();
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [type, setType] = useState("");
  const [status, setStatus] = useState("active");
  const [edit, setEdit] = useState<Emp | null>(null);
  const [cert, setCert] = useState<Emp | null>(null);
  const { data, isLoading } = useQuery({
    queryKey: ["employees", q, type, status],
    queryFn: () => api<{ items: Emp[]; total: number }>(`/employees?page_size=500&status=${status}${q ? `&q=${encodeURIComponent(q)}` : ""}${type ? `&employee_type=${type}` : ""}`),
  });
  return (
    <>
      <PageHeader title={t("Staff")} subtitle={data ? `${data.total} employees` : undefined}
        actions={can("employees.create") && <Button onClick={() => setEdit({ ...EMPTY })}><UserPlus /> Register employee</Button>} />
      <div className="mb-4 flex flex-wrap gap-2">
        <Input className="w-64" placeholder="Name, employee no, designation…" value={q} onChange={(e) => setQ(e.target.value)} />
        <Select className="w-40" value={type} onChange={(e) => setType(e.target.value)}><option value="">All staff</option><option value="teaching">Teaching</option><option value="non_teaching">Support staff</option></Select>
        <Select className="w-36" value={status} onChange={(e) => setStatus(e.target.value)}><option value="active">Active</option><option value="resigned">Resigned</option><option value="terminated">Terminated</option><option value="all">All</option></Select>
      </div>
      <DataTable rows={data?.items} loading={isLoading} rowKey={(r) => r.id}
        columns={[
          { key: "no", header: "Emp. No", cell: (r) => <span className="num text-xs">{r.employee_no}</span>, sortValue: (r) => r.employee_no },
          { key: "name", header: t("Name"), cell: (r) => <Link to={`/staff/${r.id}`} className="hover:underline"><p className="font-medium">{r.full_name}</p><p className="text-xs text-muted">{r.qualification}</p></Link>, sortValue: (r) => r.full_name },
          { key: "des", header: "Designation", cell: (r) => r.designation, sortValue: (r) => r.designation },
          { key: "type", header: "Type", cell: (r) => <Badge tone={r.employee_type === "teaching" ? "primary" : "neutral"}>{r.employee_type === "teaching" ? "Teaching" : "Support"}</Badge> },
          { key: "phone", header: "Phone", cell: (r) => <span className="num">{r.phone ?? "—"}</span> },
          { key: "join", header: "Joined", cell: (r) => <span className="num">{fmtDate(r.joining_date)}</span>, sortValue: (r) => r.joining_date },
          ...(can("payroll.view") ? [{ key: "sal", header: "Basic salary", align: "right" as const, cell: (r: Emp) => money(r.basic_salary, me?.school.currency), sortValue: (r: Emp) => Number(r.basic_salary) }] : []),
          { key: "act", header: "", align: "right", cell: (r) => (
            <div className="flex justify-end gap-1">
              {can("documents.print") && r.status === "active" && <Button size="icon-sm" variant="ghost" aria-label={`ID card of ${r.full_name}`} onClick={() => openFile(`/documents/id-cards/employees?employee_ids=${r.id}`).catch((e) => toast.error(errMsg(e)))}><IdCard /></Button>}
              {can("documents.print") && <Button size="icon-sm" variant="ghost" aria-label={`Experience certificate for ${r.full_name}`} onClick={() => setCert(r)}><FileBadge /></Button>}
              {can("employees.edit") && <Button size="icon-sm" variant="ghost" onClick={() => setEdit(r)} aria-label="Edit"><Pencil /></Button>}
            </div>) },
        ]} />
      {cert && <IssueCertificateDialog initialType="experience" person={{ id: cert.id, name: cert.full_name, detail: `${cert.employee_no} · ${cert.designation}` }} onClose={() => setCert(null)} />}
      {edit && <EmployeeDialog value={edit} onClose={() => setEdit(null)} onDone={() => qc.invalidateQueries({ queryKey: ["employees"] })} />}
    </>
  );
}

export function EmployeeDialog({ value, onClose, onDone }: { value: Emp; onClose: () => void; onDone: () => void }) {
  const { can } = useAuth();
  const [f, setF] = useState<Emp>({ ...EMPTY, ...Object.fromEntries(Object.entries(value).map(([k, v]) => [k, v ?? ""])) });
  const [busy, setBusy] = useState(false);
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const n = (v: any) => (v === "" ? null : v);
  const save = async () => {
    setBusy(true);
    const body = { ...Object.fromEntries(Object.keys(EMPTY).map((k) => [k, n(f[k])])), experience_years: Number(f.experience_years || 0), basic_salary: f.basic_salary || "0" };
    try { await api(value.id ? `/employees/${value.id}` : "/employees", { method: value.id ? "PUT" : "POST", body }); toast.success("Saved"); onDone(); onClose(); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={onClose} title={value.id ? `Edit ${value.full_name}` : "Register employee"} size="lg"
      footer={<Button loading={busy} disabled={!f.full_name || !f.designation} onClick={save}>Save</Button>}>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Full name" required><Input value={f.full_name} onChange={set("full_name")} /></Field>
        <Field label="Father/Husband name"><Input value={f.father_name} onChange={set("father_name")} /></Field>
        <Field label="CNIC"><Input value={f.cnic} onChange={set("cnic")} placeholder="35202-1234567-1" /></Field>
        <Field label="Gender"><Select value={f.gender} onChange={set("gender")}><option value="female">Female</option><option value="male">Male</option><option value="other">Other</option></Select></Field>
        <Field label="Date of birth"><Input type="date" value={f.date_of_birth} onChange={set("date_of_birth")} /></Field>
        <Field label="Phone"><Input value={f.phone} onChange={set("phone")} /></Field>
        <Field label="Email"><Input type="email" value={f.email} onChange={set("email")} /></Field>
        <Field label="Address" className="sm:col-span-2"><Input value={f.address} onChange={set("address")} /></Field>
        <Field label="Designation" required><Input value={f.designation} onChange={set("designation")} /></Field>
        <Field label="Department"><Input value={f.department} onChange={set("department")} /></Field>
        <Field label="Type"><Select value={f.employee_type} onChange={set("employee_type")}><option value="teaching">Teaching</option><option value="non_teaching">Support staff</option></Select></Field>
        <Field label="Qualification"><Input value={f.qualification} onChange={set("qualification")} /></Field>
        <Field label="Experience (years)"><Input type="number" min={0} value={f.experience_years} onChange={set("experience_years")} /></Field>
        <Field label="Joining date" required><Input type="date" value={f.joining_date} onChange={set("joining_date")} /></Field>
        {can("payroll.edit") && <Field label="Basic salary"><Input type="number" min={0} value={f.basic_salary} onChange={set("basic_salary")} /></Field>}
        {value.id && <>
          <Field label="Status"><Select value={f.status} onChange={set("status")}><option value="active">Active</option><option value="resigned">Resigned</option><option value="terminated">Terminated</option></Select></Field>
          {f.status !== "active" && <Field label="Leaving date"><Input type="date" value={f.leaving_date} onChange={set("leaving_date")} /></Field>}
        </>}
      </div>
    </Dialog>
  );
}
