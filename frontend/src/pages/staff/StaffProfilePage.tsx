import * as Tabs from "@radix-ui/react-tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Camera, CalendarPlus, Download, FileBadge, IdCard, Link2, Pencil, Plus, Trash2, Undo2, Upload, UserMinus } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { toast } from "sonner";
import { IssueCertificateDialog } from "@/components/documents/IssueCertificateDialog";
import { ApplyLeaveDialog, BalanceCards, LeaveStatus } from "@/components/staff/LeaveDialogs";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, CardHeader, CardTitle, Empty, Field, Input, Select, Skeleton, Textarea } from "@/components/ui/primitives";
import { api, fetchBlobUrl, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";
import { type BalanceT, type LeaveT } from "@/lib/staff";
import { fmtDate, initials, isoToday, money, titleCase } from "@/lib/utils";
import { tabCls } from "@/pages/exams/ExamDetailPage";
import { EmployeeDialog } from "@/pages/StaffPage";

type Profile = Record<string, any> & {
  id: number; full_name: string; employee_no: string; status: string; has_photo: boolean;
  login: { username: string; is_active: boolean } | null;
  assignments: { id: number; section: string; subject: string }[]; class_teacher_of: string[];
  attendance: Record<string, number | null>; leave_balances: BalanceT[]; service_years: number;
};
const DOC_TYPES: [string, string][] = [["cnic", "CNIC copy"], ["degree", "Degree / certificate"], ["experience_letter", "Experience letter"],
  ["contract", "Contract"], ["appointment_letter", "Appointment letter"], ["medical", "Medical"], ["other", "Other"]];
const SEP_KINDS: [string, string][] = [["resignation", "Resignation"], ["termination", "Termination"], ["retirement", "Retirement"], ["contract_end", "Contract ended"]];

function Info({ label, value }: { label: string; value: React.ReactNode }) {
  return <div><dt className="text-xs text-muted">{label}</dt><dd className="mt-0.5 text-sm">{value || "—"}</dd></div>;
}

export default function StaffProfilePage() {
  const { id = "" } = useParams();
  const { can, me } = useAuth();
  const qc = useQueryClient();
  const { data: p, isLoading, error } = useQuery({ queryKey: ["employee-profile", id], queryFn: () => api<Profile>(`/employees/${id}/profile`) });
  const [photo, setPhoto] = useState<string | null>(null);
  const [edit, setEdit] = useState(false);
  const [cert, setCert] = useState(false);
  const photoInput = useRef<HTMLInputElement>(null);
  useEffect(() => {
    let url: string | null = null;
    if (p?.has_photo) fetchBlobUrl(`/employees/${id}/photo`).then((u) => setPhoto((url = u)));
    return () => { if (url) URL.revokeObjectURL(url); };
  }, [p?.has_photo, id]);
  const refresh = () => {
    for (const k of [["employee-profile", id], ["employees"], ["employees-lite"], ["employee-leave", id], ["employee-seps", id]]) qc.invalidateQueries({ queryKey: k });
  };
  if (error) return <Empty title="Employee not found" hint={(error as Error).message} />;
  if (isLoading || !p) return <Skeleton className="h-64" />;
  const uploadPhoto = async (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    try {
      await api(`/employees/${id}/photo`, { form: fd });
      toast.success("Photo updated");
      setPhoto(await fetchBlobUrl(`/employees/${id}/photo`));
      refresh();
    } catch (e) { toast.error(errMsg(e)); }
  };
  const att = p.attendance;
  return (
    <>
      <Card className="mb-4">
        <CardContent className="flex flex-wrap items-center gap-5 pt-5">
          <button className="group relative grid size-20 shrink-0 place-items-center overflow-hidden rounded-xl bg-primary-soft text-xl font-semibold text-primary"
            onClick={() => can("employees.edit") && photoInput.current?.click()} aria-label="Change photo">
            {photo ? <img src={photo} alt="" className="size-full object-cover" /> : initials(p.full_name)}
            {can("employees.edit") && <span className="absolute inset-0 hidden place-items-center bg-black/40 text-white group-hover:grid"><Camera className="size-5" /></span>}
          </button>
          <input ref={photoInput} type="file" accept="image/png,image/jpeg" hidden onChange={(e) => e.target.files?.[0] && uploadPhoto(e.target.files[0])} />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-xl font-semibold">{p.full_name}</h1>
              <Badge tone={p.status === "active" ? "success" : "warning"}>{titleCase(p.status)}</Badge>
              <Badge tone={p.employee_type === "teaching" ? "primary" : "neutral"}>{p.employee_type === "teaching" ? "Teaching" : "Support staff"}</Badge>
            </div>
            <p className="mt-1 text-sm text-muted"><span className="num">{p.employee_no}</span> · {p.designation}{p.department && ` · ${p.department}`}</p>
            <p className="text-sm text-muted">Joined {fmtDate(p.joining_date)} · {p.service_years} years of service{p.leaving_date && ` · left ${fmtDate(p.leaving_date)}`}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            {can("employees.edit") && <Button variant="outline" onClick={() => setEdit(true)}><Pencil /> Edit</Button>}
            {can("documents.print") && p.status === "active" && <Button variant="outline" onClick={() => openFile(`/documents/id-cards/employees?employee_ids=${id}`).catch((e) => toast.error(errMsg(e)))}><IdCard /> ID card</Button>}
            {can("documents.print") && <Button variant="outline" onClick={() => setCert(true)}><FileBadge /> Experience certificate</Button>}
          </div>
        </CardContent>
      </Card>
      <Tabs.Root defaultValue="overview">
        <Tabs.List className="mb-4 flex gap-1 overflow-x-auto border-b border-border">
          {["overview", "leave", "documents", "evaluations", "separation"].map((t) => <Tabs.Trigger key={t} value={t} className={tabCls}>{titleCase(t)}</Tabs.Trigger>)}
        </Tabs.List>
        <Tabs.Content value="overview" className="grid gap-4 lg:grid-cols-3">
          <Card className="lg:col-span-2"><CardContent className="pt-5">
            <dl className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
              <Info label="Father / husband" value={p.father_name} />
              <Info label="CNIC" value={p.cnic && <span className="num">{p.cnic}</span>} />
              <Info label="Gender" value={titleCase(p.gender)} />
              <Info label="Date of birth" value={fmtDate(p.date_of_birth)} />
              <Info label="Phone" value={p.phone && <span className="num">{p.phone}</span>} />
              <Info label="Email" value={p.email} />
              <Info label="Address" value={p.address} />
              <Info label="Qualification" value={p.qualification} />
              <Info label="Experience before joining" value={`${p.experience_years} year(s)`} />
              {p.basic_salary != null && <Info label="Basic salary" value={money(p.basic_salary, me?.school.currency)} />}
              <Info label="Class teacher of" value={p.class_teacher_of.join(", ")} />
            </dl>
          </CardContent></Card>
          <div className="grid content-start gap-4">
            <Card>
              <CardHeader><CardTitle>Attendance this session</CardTitle></CardHeader>
              <CardContent>
                <p className="text-2xl font-semibold num">{att.percentage != null ? `${att.percentage}%` : "—"}</p>
                <p className="text-xs text-muted">Present {att.present} · late {att.late} · half day {att.half_day} · absent {att.absent} · leave {att.leave}</p>
                {can("staff_attendance.view") && <Link to="/staff/attendance" className="mt-2 inline-block text-xs text-primary hover:underline">Staff attendance register</Link>}
              </CardContent>
            </Card>
            <LoginCard p={p} onDone={refresh} />
          </div>
          <Card className="lg:col-span-3">
            <CardHeader><CardTitle>Classes and subjects this session</CardTitle></CardHeader>
            <CardContent>
              {p.assignments.length ? (
                <div className="flex flex-wrap gap-2">{p.assignments.map((a) => <Badge key={a.id} tone="primary">{a.section} · {a.subject}</Badge>)}</div>
              ) : <p className="text-sm text-muted">No subjects assigned. Assign them under Classes.</p>}
              {can("timetable.view") && <Link to={`/timetable?teacher=${p.id}`} className="mt-3 inline-block text-sm text-primary hover:underline">View weekly timetable</Link>}
            </CardContent>
          </Card>
        </Tabs.Content>
        <Tabs.Content value="leave"><LeaveTab p={p} /></Tabs.Content>
        <Tabs.Content value="documents"><DocumentsTab id={p.id} /></Tabs.Content>
        <Tabs.Content value="evaluations"><EvaluationsTab p={p} /></Tabs.Content>
        <Tabs.Content value="separation"><SeparationTab p={p} onDone={refresh} /></Tabs.Content>
      </Tabs.Root>
      {edit && <EmployeeDialog value={p} onClose={() => setEdit(false)} onDone={refresh} />}
      {cert && <IssueCertificateDialog initialType="experience" person={{ id: p.id, name: p.full_name, detail: `${p.employee_no} · ${p.designation}` }} onClose={() => setCert(false)} />}
    </>
  );
}

function LoginCard({ p, onDone }: { p: Profile; onDone: () => void }) {
  const { can } = useAuth();
  const allowed = can("employees.edit") && can("users.edit");
  const [open, setOpen] = useState(false);
  const [userId, setUserId] = useState("");
  const users = useQuery({ queryKey: ["users", ""], queryFn: () => api<{ items: { id: number; username: string; full_name: string; roles: string[] }[] }>("/users?page_size=500"), enabled: open });
  const link = async (uid: number | null) => {
    try { await api(`/employees/${p.id}/login`, { method: "PUT", body: { user_id: uid } }); toast.success(uid ? "Login linked" : "Login unlinked"); onDone(); setOpen(false); }
    catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <Card>
      <CardHeader><CardTitle>Login</CardTitle></CardHeader>
      <CardContent>
        {p.login ? <p className="text-sm"><span className="num">{p.login.username}</span> {p.login.is_active ? <Badge tone="success">Active</Badge> : <Badge tone="danger">Disabled</Badge>}</p>
          : <p className="text-sm text-muted">No login linked. Their own leave, timetable and teaching scope need one.</p>}
        {allowed && (
          <div className="mt-2 flex gap-2">
            <Button size="sm" variant="outline" onClick={() => setOpen(true)}><Link2 /> {p.login ? "Change" : "Link login"}</Button>
            {p.login && <Button size="sm" variant="ghost" onClick={() => link(null)}>Unlink</Button>}
          </div>
        )}
      </CardContent>
      {open && (
        <Dialog open onOpenChange={setOpen} title="Link a login" size="sm" description="Create the login first under Users if it does not exist."
          footer={<Button disabled={!userId} onClick={() => link(Number(userId))}>Link</Button>}>
          <Select value={userId} onChange={(e) => setUserId(e.target.value)} aria-label="Login">
            <option value="">Choose…</option>
            {users.data?.items.filter((u) => !u.roles.every((r) => r === "parent" || r === "student")).map((u) => <option key={u.id} value={u.id}>{u.username} — {u.full_name}</option>)}
          </Select>
        </Dialog>
      )}
    </Card>
  );
}

function LeaveTab({ p }: { p: Profile }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const [apply, setApply] = useState(false);
  const { data } = useQuery({ queryKey: ["employee-leave", String(p.id)], queryFn: () => api<{ balances: BalanceT[]; items: LeaveT[] }>(`/employees/${p.id}/leave`) });
  const refresh = () => { for (const k of [["employee-leave", String(p.id)], ["leave"], ["employee-profile", String(p.id)]]) qc.invalidateQueries({ queryKey: k }); };
  return (
    <div className="grid gap-4">
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted">Balances for the current academic session</p>
        <div className="flex gap-2">
          <Button variant="outline" asChild><Link to="/leave">All leave requests</Link></Button>
          {can("employees.edit") && p.status === "active" && <Button onClick={() => setApply(true)}><CalendarPlus /> Record leave</Button>}
        </div>
      </div>
      {data && <BalanceCards balances={data.balances} />}
      <DataTable rows={data?.items} rowKey={(r) => r.id} empty="No leave applications"
        columns={[
          { key: "no", header: "No.", cell: (r) => <span className="num text-xs">{r.leave_no}</span> },
          { key: "type", header: "Type", cell: (r) => r.leave_type },
          { key: "d", header: "Dates", cell: (r) => <span className="num">{fmtDate(r.start_date)}{r.end_date !== r.start_date && ` – ${fmtDate(r.end_date)}`}</span>, sortValue: (r) => r.start_date },
          { key: "days", header: "Days", align: "right", cell: (r) => <span className="num">{r.days}</span> },
          { key: "reason", header: "Reason", cell: (r) => <span className="line-clamp-2 max-w-72 text-sm">{r.reason}</span> },
          { key: "st", header: "Status", cell: (r) => <LeaveStatus l={r} /> },
        ]} />
      {apply && <ApplyLeaveDialog employee={p} balances={data?.balances} onClose={() => setApply(false)} onDone={refresh} />}
    </div>
  );
}

function DocumentsTab({ id }: { id: number }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const docs = useQuery({ queryKey: ["employee-docs", id], queryFn: () => api<any[]>(`/employees/${id}/documents`) });
  const [open, setOpen] = useState(false);
  const [del, setDel] = useState<any>(null);
  const [f, setF] = useState<{ doc_type: string; title: string; file: File | null }>({ doc_type: "cnic", title: "", file: null });
  const [busy, setBusy] = useState(false);
  const refresh = () => qc.invalidateQueries({ queryKey: ["employee-docs", id] });
  const upload = async () => {
    const fd = new FormData();
    fd.append("doc_type", f.doc_type);
    if (f.title.trim()) fd.append("title", f.title.trim());
    fd.append("file", f.file!);
    setBusy(true);
    try { await api(`/employees/${id}/documents`, { form: fd }); toast.success("Uploaded"); refresh(); setOpen(false); setF({ doc_type: "cnic", title: "", file: null }); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Card><CardContent className="pt-5">
      <div className="mb-3 flex items-center justify-between">
        <p className="text-sm text-muted">Employment documents: CNIC, degrees, letters and contracts (PDF, PNG or JPEG).</p>
        {can("employees.edit") && <Button variant="outline" onClick={() => setOpen(true)}><Upload /> Upload</Button>}
      </div>
      <DataTable rows={docs.data} loading={docs.isLoading} rowKey={(r) => r.id} empty="No documents uploaded"
        columns={[
          { key: "t", header: "Type", cell: (r) => DOC_TYPES.find(([k]) => k === r.doc_type)?.[1] ?? r.doc_type },
          { key: "n", header: "Document", cell: (r) => <><p>{r.title ?? r.original_name}</p>{r.title && <p className="text-xs text-muted">{r.original_name}</p>}</> },
          { key: "s", header: "Size", align: "right", cell: (r) => <span className="num">{Math.max(1, Math.round(r.size_bytes / 1024))} KB</span> },
          { key: "u", header: "Uploaded", cell: (r) => <span className="text-sm">{fmtDate(r.uploaded_at)}{r.uploaded_by && <span className="text-muted"> · {r.uploaded_by}</span>}</span> },
          { key: "a", header: "", align: "right", cell: (r) => (
            <div className="flex justify-end gap-1">
              <Button size="icon-sm" variant="ghost" aria-label={`Open ${r.original_name}`} onClick={() => openFile(`/employees/${id}/documents/${r.id}`).catch((e) => toast.error(errMsg(e)))}><Download /></Button>
              {can("employees.edit") && <Button size="icon-sm" variant="ghost" aria-label={`Delete ${r.original_name}`} onClick={() => setDel(r)}><Trash2 className="text-danger" /></Button>}
            </div>) },
        ]} />
      {open && (
        <Dialog open onOpenChange={setOpen} title="Upload document" description="PDF, PNG or JPEG" size="sm"
          footer={<Button loading={busy} disabled={!f.file} onClick={upload}>Upload</Button>}>
          <div className="grid gap-3">
            <Field label="Type"><Select value={f.doc_type} onChange={(e) => setF({ ...f, doc_type: e.target.value })}>{DOC_TYPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
            <Field label="Title (optional)"><Input value={f.title} maxLength={150} placeholder="e.g. B.Ed degree" onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
            <Input type="file" accept=".pdf,.png,.jpg,.jpeg" onChange={(e) => setF({ ...f, file: e.target.files?.[0] ?? null })} />
          </div>
        </Dialog>
      )}
      <ConfirmDialog open={!!del} onOpenChange={(o) => !o && setDel(null)} danger title="Delete document" confirmLabel="Delete"
        message={del && `Delete ${del.original_name}? This is recorded in the audit log.`}
        onConfirm={async () => {
          try { await api(`/employees/${id}/documents/${del.id}`, { method: "DELETE" }); toast.success("Deleted"); refresh(); }
          catch (e) { toast.error(errMsg(e)); throw e; }
        }} />
    </CardContent></Card>
  );
}

type Crit = { key: string; label: string; max: number };
function EvaluationsTab({ p }: { p: Profile }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const evals = useQuery({ queryKey: ["evaluations", p.id], queryFn: () => api<any[]>(`/employees/${p.id}/evaluations`) });
  const crit = useQuery({ queryKey: ["eval-criteria"], queryFn: () => api<Crit[]>("/evaluation-criteria") });
  const [open, setOpen] = useState(false);
  const [del, setDel] = useState<any>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["evaluations", p.id] });
  return (
    <div className="grid gap-4">
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted">Performance evaluations by the principal or management.</p>
        {can("employees.approve") && <Button onClick={() => setOpen(true)} disabled={!crit.data}><Plus /> New evaluation</Button>}
      </div>
      {evals.data?.length === 0 && <Card><Empty title="No evaluations yet" /></Card>}
      {evals.data?.map((v) => (
        <Card key={v.id}>
          <CardContent className="pt-5">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <p className="font-medium">{v.period_label} <span className="text-sm font-normal text-muted">· {fmtDate(v.eval_date)}{v.evaluator && ` · by ${v.evaluator}`}</span></p>
                <p className="text-2xl font-semibold num">{Number(v.percent)}%</p>
              </div>
              {can("employees.approve") && can("employees.delete") && <Button size="icon-sm" variant="ghost" aria-label="Delete evaluation" onClick={() => setDel(v)}><Trash2 className="text-danger" /></Button>}
            </div>
            <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
              {v.scores.map((s: any) => (
                <div key={s.key}>
                  <div className="flex justify-between text-xs"><span>{s.label}</span><span className="num">{s.score}/{s.max}</span></div>
                  <div className="mt-1 h-1.5 rounded-full bg-surface-2"><div className="h-1.5 rounded-full bg-primary" style={{ width: `${(s.score / s.max) * 100}%` }} /></div>
                </div>
              ))}
            </div>
            {(v.strengths || v.improvements || v.remarks) && (
              <dl className="mt-3 grid gap-3 text-sm sm:grid-cols-3">
                {v.strengths && <Info label="Strengths" value={v.strengths} />}
                {v.improvements && <Info label="Areas to improve" value={v.improvements} />}
                {v.remarks && <Info label="Remarks" value={v.remarks} />}
              </dl>
            )}
          </CardContent>
        </Card>
      ))}
      {open && crit.data && <EvaluationDialog p={p} criteria={crit.data} onClose={() => setOpen(false)} onDone={refresh} />}
      <ConfirmDialog open={!!del} onOpenChange={(o) => !o && setDel(null)} danger title="Delete evaluation" confirmLabel="Delete"
        message={del && `Delete the ${del.period_label} evaluation (${Number(del.percent)}%)?`}
        onConfirm={async () => {
          try { await api(`/evaluations/${del.id}`, { method: "DELETE" }); toast.success("Deleted"); refresh(); }
          catch (e) { toast.error(errMsg(e)); throw e; }
        }} />
    </div>
  );
}

function EvaluationDialog({ p, criteria, onClose, onDone }: { p: Profile; criteria: Crit[]; onClose: () => void; onDone: () => void }) {
  const [scores, setScores] = useState<Record<string, string>>({});
  const [f, setF] = useState({ eval_date: isoToday(), period_label: "", strengths: "", improvements: "", remarks: "" });
  const [busy, setBusy] = useState(false);
  const bad = criteria.filter((c) => scores[c.key] === undefined || scores[c.key] === "" || Number(scores[c.key]) < 0 || Number(scores[c.key]) > c.max);
  const total = criteria.reduce((a, c) => a + (Number(scores[c.key]) || 0), 0);
  const outOf = criteria.reduce((a, c) => a + c.max, 0);
  const save = async () => {
    setBusy(true);
    try {
      await api(`/employees/${p.id}/evaluations`, { body: { ...f, scores: Object.fromEntries(criteria.map((c) => [c.key, Number(scores[c.key])])), strengths: f.strengths || null, improvements: f.improvements || null, remarks: f.remarks || null } });
      toast.success("Evaluation saved"); onDone(); onClose();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={onClose} title={`Evaluate ${p.full_name}`} size="lg"
      footer={<><span className="mr-auto self-center text-sm text-muted">Total <b className="num">{total}</b> / {outOf} ({outOf ? Math.round((total / outOf) * 1000) / 10 : 0}%)</span>
        <Button loading={busy} disabled={bad.length > 0 || f.period_label.trim().length < 2} onClick={save}>Save</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Date" required><Input type="date" value={f.eval_date} max={isoToday()} onChange={(e) => setF({ ...f, eval_date: e.target.value })} /></Field>
        <Field label="Period" required><Input value={f.period_label} maxLength={40} placeholder="e.g. First Term, December" onChange={(e) => setF({ ...f, period_label: e.target.value })} /></Field>
      </div>
      <div className="mt-4 grid gap-2">
        {criteria.map((c) => {
          const v = scores[c.key] ?? "";
          const invalid = v !== "" && (Number(v) < 0 || Number(v) > c.max);
          return (
            <div key={c.key} className="flex items-center justify-between gap-3">
              <label htmlFor={`c-${c.key}`} className="text-sm">{c.label}</label>
              <div className="flex items-center gap-2">
                <Input id={`c-${c.key}`} type="number" min={0} max={c.max} step="0.5" className={`w-20 text-right ${invalid ? "border-danger" : ""}`} value={v} onChange={(e) => setScores({ ...scores, [c.key]: e.target.value })} />
                <span className="w-10 text-sm text-muted">/ {c.max}</span>
              </div>
            </div>
          );
        })}
      </div>
      <div className="mt-4 grid gap-3 sm:grid-cols-3">
        <Field label="Strengths"><Textarea value={f.strengths} onChange={(e) => setF({ ...f, strengths: e.target.value })} /></Field>
        <Field label="Areas to improve"><Textarea value={f.improvements} onChange={(e) => setF({ ...f, improvements: e.target.value })} /></Field>
        <Field label="Remarks"><Textarea value={f.remarks} onChange={(e) => setF({ ...f, remarks: e.target.value })} /></Field>
      </div>
    </Dialog>
  );
}

function SeparationTab({ p, onDone }: { p: Profile; onDone: () => void }) {
  const { can } = useAuth();
  const seps = useQuery({ queryKey: ["employee-seps", String(p.id)], queryFn: () => api<any[]>(`/employees/${p.id}/separations`) });
  const [open, setOpen] = useState(false);
  const [cancel, setCancel] = useState<any>(null);
  const [f, setF] = useState({ kind: "resignation", notice_date: isoToday(), last_working_day: isoToday(), reason: "", clearance_notes: "" });
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      const r = await api<any>(`/employees/${p.id}/separation`, { body: { ...f, clearance_notes: f.clearance_notes || null } });
      const e = r.effects;
      toast.success(["Separation recorded", e.login_disabled && "login disabled", e.timetable_periods_cleared && `${e.timetable_periods_cleared} timetable period(s) freed`,
        e.class_teacher_of.length && `class teacher removed from ${e.class_teacher_of.join(", ")}`, e.pending_leave_cancelled && `${e.pending_leave_cancelled} pending leave cancelled`].filter(Boolean).join(" · "));
      onDone(); setOpen(false);
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <div className="grid gap-4">
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted">Resignation, termination and retirement records. Once the last working day has passed, the login is closed and their classes and timetable periods are freed.</p>
        {can("employees.approve") && p.status === "active" && <Button variant="outline" onClick={() => setOpen(true)}><UserMinus /> Record separation</Button>}
      </div>
      <DataTable rows={seps.data} loading={seps.isLoading} rowKey={(r) => r.id} empty="No resignation or termination records"
        columns={[
          { key: "k", header: "Type", cell: (r) => <>{SEP_KINDS.find(([k]) => k === r.kind)?.[1]}{r.cancelled_at && <Badge className="ml-1">Cancelled</Badge>}</> },
          { key: "n", header: "Notice", cell: (r) => <span className="num">{fmtDate(r.notice_date)}</span> },
          { key: "l", header: "Last working day", cell: (r) => <span className="num">{fmtDate(r.last_working_day)}</span> },
          { key: "r", header: "Reason", cell: (r) => <div className="max-w-80 text-sm"><p>{r.reason}</p>{r.clearance_notes && <p className="text-xs text-muted">Clearance: {r.clearance_notes}</p>}{r.cancel_reason && <p className="text-xs text-muted">Cancelled: {r.cancel_reason}</p>}</div> },
          { key: "b", header: "Recorded by", cell: (r) => <span className="text-sm">{r.recorded_by}<br /><span className="text-xs text-muted">{fmtDate(r.recorded_at)}</span></span> },
          { key: "a", header: "", align: "right", cell: (r) => can("employees.approve") && !r.cancelled_at && <Button size="sm" variant="ghost" onClick={() => setCancel(r)}><Undo2 /> Cancel</Button> },
        ]} />
      {open && (
        <Dialog open onOpenChange={setOpen} title={`Separation of ${p.full_name}`} size="md"
          footer={<Button variant="danger" loading={busy} disabled={f.reason.trim().length < 3 || f.last_working_day < f.notice_date} onClick={save}>Record</Button>}>
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Type"><Select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>{SEP_KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
            <Field label="Notice date"><Input type="date" value={f.notice_date} onChange={(e) => setF({ ...f, notice_date: e.target.value })} /></Field>
            <Field label="Last working day" error={f.last_working_day < f.notice_date ? "Before the notice date" : undefined}><Input type="date" value={f.last_working_day} min={f.notice_date} onChange={(e) => setF({ ...f, last_working_day: e.target.value })} /></Field>
            <Field label="Reason" required className="sm:col-span-3"><Textarea value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} /></Field>
            <Field label="Clearance notes" hint="Returned items, dues, handover" className="sm:col-span-3"><Textarea value={f.clearance_notes} onChange={(e) => setF({ ...f, clearance_notes: e.target.value })} /></Field>
          </div>
          <p className="mt-3 text-xs text-muted">Payroll pays up to the last working day. Pending leave after that day is cancelled.</p>
        </Dialog>
      )}
      <ConfirmDialog open={!!cancel} onOpenChange={(o) => !o && setCancel(null)} title="Cancel separation" requireReason confirmLabel="Cancel separation"
        message="The employee becomes active again. A disabled login stays disabled until it is enabled under Users; freed classes and periods are not restored automatically."
        onConfirm={async (reason) => {
          try { const r = await api<any>(`/separations/${cancel.id}/cancel`, { body: { reason } }); toast.success(r.note ?? "Employee is active again"); onDone(); }
          catch (e) { toast.error(errMsg(e)); throw e; }
        }} />
    </div>
  );
}
