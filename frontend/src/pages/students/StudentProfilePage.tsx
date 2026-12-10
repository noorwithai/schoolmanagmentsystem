import * as Tabs from "@radix-ui/react-tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRightLeft, Camera, FileBadge, FileText, IdCard, Pencil, Printer, Trash2, Upload, UserMinus, Wallet } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { IssueCertificateDialog } from "@/components/documents/IssueCertificateDialog";
import { ParentLogin } from "@/components/students/ParentLogin";
import { StudentAcademicTab } from "@/components/students/StudentAcademicTab";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, Empty, Field, Input, Select, Skeleton, Textarea } from "@/components/ui/primitives";
import { api, fetchBlobUrl, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg, useSectionOptions } from "@/lib/hooks";
import { fmtDate, initials, isoToday, titleCase } from "@/lib/utils";

function Info({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="mt-0.5 text-sm">{value || "—"}</dd>
    </div>
  );
}

const tabCls = "border-b-2 border-transparent px-3 py-2 text-sm text-muted data-[state=active]:border-primary data-[state=active]:font-medium data-[state=active]:text-primary";

export default function StudentProfilePage() {
  const { id } = useParams();
  const { can } = useAuth();
  const nav = useNavigate();
  const qc = useQueryClient();
  const { options } = useSectionOptions();
  const { data: s, isLoading, error } = useQuery({ queryKey: ["student", id], queryFn: () => api<any>(`/students/${id}`) });
  const att = useQuery({ queryKey: ["student-att", id], queryFn: () => api<any>(`/attendance/students/${id}/history`), enabled: can("attendance.view") });
  const hist = useQuery({ queryKey: ["student-hist", id], queryFn: () => api<any[]>(`/students/${id}/history`) });
  const [photo, setPhoto] = useState<string | null>(null);
  const [transferOpen, setTransferOpen] = useState(false);
  const [withdrawOpen, setWithdrawOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [docOpen, setDocOpen] = useState(false);
  const [certOpen, setCertOpen] = useState(false);
  const photoInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let url: string | null = null;
    if (s?.has_photo) fetchBlobUrl(`/students/${id}/photo`).then((u) => setPhoto((url = u)));
    return () => { if (url) URL.revokeObjectURL(url); };
  }, [s?.has_photo, id]);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["student", id] });
    qc.invalidateQueries({ queryKey: ["students"] });
    qc.invalidateQueries({ queryKey: ["student-hist", id] });
  };

  if (error) return <Empty title="Student not found" hint={(error as Error).message} />;
  if (isLoading || !s) return <Skeleton className="h-64" />;

  const uploadPhoto = async (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    try {
      await api(`/students/${id}/photo`, { form: fd });
      toast.success("Photo updated");
      refresh();
      setPhoto(await fetchBlobUrl(`/students/${id}/photo`));
    } catch (e) { toast.error(errMsg(e)); }
  };

  return (
    <>
      <Card className="mb-4">
        <CardContent className="flex flex-wrap items-center gap-5 pt-5">
          <button
            className="group relative grid size-20 shrink-0 place-items-center overflow-hidden rounded-xl bg-primary-soft text-xl font-semibold text-primary"
            onClick={() => can("students.edit") && photoInput.current?.click()}
            aria-label="Change photo"
          >
            {photo ? <img src={photo} alt="" className="size-full object-cover" /> : initials(s.full_name)}
            {can("students.edit") && <span className="absolute inset-0 hidden place-items-center bg-black/40 text-white group-hover:grid"><Camera className="size-5" /></span>}
          </button>
          <input ref={photoInput} type="file" accept="image/png,image/jpeg" hidden onChange={(e) => e.target.files?.[0] && uploadPhoto(e.target.files[0])} />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-xl font-semibold">{s.full_name}</h1>
              <Badge tone={s.status === "active" ? "success" : "warning"}>{titleCase(s.status)}</Badge>
            </div>
            <p className="mt-1 text-sm text-muted">
              <span className="num">{s.admission_no}</span> · GR <span className="num">{s.gr_no}</span>
              {s.class_name && <> · {s.class_name} - {s.section_name} · Roll {s.roll_no}</>}
            </p>
            <p className="text-sm text-muted">S/D/o {s.father_name}{s.parent_phone && <> · <span className="num">{s.parent_phone}</span></>}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            {can("fees.view") && <Button variant="outline" asChild><Link to={`/fees/students/${id}`}><Wallet /> Fee account</Link></Button>}
            {can("students.edit") && <Button variant="outline" asChild><Link to={`/students/${id}/edit`}><Pencil /> Edit</Link></Button>}
            {can("students.edit") && s.status === "active" && <Button variant="outline" onClick={() => setTransferOpen(true)}><ArrowRightLeft /> Transfer</Button>}
            {can("students.approve") && s.status === "active" && <Button variant="outline" onClick={() => setWithdrawOpen(true)}><UserMinus /> Withdraw</Button>}
            {can("documents.print") && <Button variant="outline" onClick={() => setCertOpen(true)}><FileBadge /> Certificate</Button>}
            {can("documents.print") && s.status === "active" && <Button variant="outline" onClick={() => openFile(`/documents/id-cards/students?student_ids=${id}`).catch((e) => toast.error(errMsg(e)))}><IdCard /> ID card</Button>}
            {can("documents.print") && <Button variant="outline" onClick={() => openFile(`/documents/admission-form?student_id=${id}`).catch((e) => toast.error(errMsg(e)))}><Printer /> Admission form</Button>}
            {can("students.delete") && <Button variant="ghost" size="icon" onClick={() => setDeleteOpen(true)} aria-label="Delete"><Trash2 className="text-danger" /></Button>}
          </div>
        </CardContent>
      </Card>

      <Tabs.Root defaultValue="profile">
        <Tabs.List className="mb-4 flex gap-1 overflow-x-auto border-b border-border">
          {["profile", "family", "history", "attendance", ...(can("exams.view") || can("documents.view") ? ["academic"] : []), "documents", "audit"].map((t) => (
            <Tabs.Trigger key={t} value={t} className={tabCls}>{t === "audit" ? "Change log" : t === "academic" ? "Results & certificates" : titleCase(t)}</Tabs.Trigger>
          ))}
        </Tabs.List>
        <Tabs.Content value="profile">
          <Card><CardContent className="pt-5">
            <dl className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
              <Info label="Date of birth" value={fmtDate(s.date_of_birth)} />
              <Info label="Gender" value={titleCase(s.gender)} />
              <Info label="B-Form" value={s.b_form_no} />
              <Info label="Blood group" value={s.blood_group} />
              <Info label="Mother's name" value={s.mother_name} />
              <Info label="Religion" value={s.religion} />
              <Info label="Nationality" value={s.nationality} />
              <Info label="Admission date" value={fmtDate(s.admission_date)} />
              <Info label="Address" value={[s.address, s.city].filter(Boolean).join(", ")} />
              <Info label="WhatsApp" value={s.parent_whatsapp} />
              <Info label="Emergency contact" value={s.emergency_contact_name && `${s.emergency_contact_name} (${s.emergency_contact_phone ?? "—"})`} />
              <Info label="Previous school" value={s.previous_school} />
              <Info label="Fee category" value={s.fee_category_name ?? "Regular"} />
              <Info label="Personal discount" value={`${Number(s.discount_percent)}%`} />
              <Info label="Scholarship" value={s.scholarship_note} />
              <Info label="Medical" value={s.medical_info} />
              {s.status !== "active" && <>
                <Info label="Leaving date" value={fmtDate(s.leaving_date)} />
                <Info label="Leaving reason" value={s.leaving_reason} />
                <Info label="SLC number" value={s.slc_no} />
              </>}
            </dl>
          </CardContent></Card>
        </Tabs.Content>
        <Tabs.Content value="family" className="grid gap-4 lg:grid-cols-2">
          <Card><CardContent className="pt-5">
            <h3 className="mb-3 text-sm font-semibold">Guardians</h3>
            {s.guardians.length === 0 && <p className="text-sm text-muted">No guardian linked.</p>}
            {s.guardians.map((g: any) => (
              <div key={g.id} className="mb-3 rounded-lg border border-border p-3 text-sm">
                <p className="font-medium">{g.full_name} <span className="text-xs text-muted">({g.relation})</span></p>
                <p className="num text-muted">{g.phone}{g.whatsapp && ` · WA ${g.whatsapp}`}</p>
                <p className="text-muted">{g.cnic ?? "CNIC not recorded"}{g.occupation && ` · ${g.occupation}`}</p>
                <ParentLogin guardianId={g.id} />
              </div>
            ))}
          </CardContent></Card>
          <Card><CardContent className="pt-5">
            <h3 className="mb-3 text-sm font-semibold">Siblings in this school</h3>
            {s.siblings.length === 0 && <p className="text-sm text-muted">No siblings found.</p>}
            {s.siblings.map((x: any) => (
              <Link key={x.id} to={`/students/${x.id}`} className="mb-2 flex items-center justify-between rounded-lg border border-border p-3 text-sm hover:bg-surface-2">
                <span className="font-medium">{x.full_name}</span>
                <span className="text-muted">{x.class_name} - {x.section_name}</span>
              </Link>
            ))}
          </CardContent></Card>
        </Tabs.Content>
        <Tabs.Content value="history">
          <Card><CardContent className="pt-5">
            <table className="w-full text-sm">
              <thead className="text-xs text-muted"><tr className="text-start">{["Session", "Class", "Roll", "From", "To", "Status", "Remarks"].map((h) => <th key={h} className="pb-2 text-start font-medium">{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-border">
                {s.enrollments.map((e: any) => (
                  <tr key={e.id}><td className="py-2">{e.session}</td><td>{e.class_name} - {e.section_name}</td><td>{e.roll_no}</td>
                    <td className="num">{fmtDate(e.start_date)}</td><td className="num">{fmtDate(e.end_date)}</td>
                    <td><Badge tone={e.status === "active" ? "success" : "neutral"}>{e.status}</Badge></td><td className="text-muted">{e.remarks}</td></tr>
                ))}
              </tbody>
            </table>
          </CardContent></Card>
        </Tabs.Content>
        <Tabs.Content value="attendance">
          <Card><CardContent className="pt-5">
            {!att.data ? <Skeleton className="h-24" /> : (
              <>
                <div className="mb-4 flex flex-wrap gap-6 text-sm">
                  <div><p className="text-xs text-muted">Attendance this session</p><p className="num text-2xl font-semibold">{att.data.percentage ?? "—"}{att.data.percentage != null && "%"}</p></div>
                  {Object.entries(att.data.totals).map(([k, v]) => <div key={k}><p className="text-xs text-muted">{titleCase(k)}</p><p className="num text-lg font-semibold">{v as number}</p></div>)}
                </div>
                <div className="flex flex-wrap gap-2">
                  {att.data.monthly.map((m: any) => (
                    <div key={m.month} className="rounded-lg border border-border px-3 py-2 text-center text-xs">
                      <p className="text-muted">{m.month}</p><p className="num text-sm font-semibold">{m.percentage ?? "—"}%</p>
                    </div>
                  ))}
                </div>
              </>
            )}
          </CardContent></Card>
        </Tabs.Content>
        <Tabs.Content value="academic"><StudentAcademicTab studentId={Number(id)} /></Tabs.Content>
        <Tabs.Content value="documents">
          <Card><CardContent className="pt-5">
            <div className="mb-3 flex justify-between">
              <h3 className="text-sm font-semibold">Documents</h3>
              {can("students.edit") && <Button size="sm" variant="outline" onClick={() => setDocOpen(true)}><Upload /> Upload</Button>}
            </div>
            {s.documents.length === 0 && <p className="text-sm text-muted">No documents uploaded (B-Form copy, previous result, etc.).</p>}
            <ul className="divide-y divide-border">
              {s.documents.map((d: any) => (
                <li key={d.id} className="flex items-center justify-between py-2 text-sm">
                  <button className="flex items-center gap-2 hover:text-primary" onClick={() => openFile(`/students/${id}/documents/${d.id}`)}>
                    <FileText className="size-4 text-muted" /> {d.original_name}
                  </button>
                  <span className="text-xs text-muted">{d.doc_type} · {(d.size_bytes / 1024).toFixed(0)} KB</span>
                </li>
              ))}
            </ul>
          </CardContent></Card>
        </Tabs.Content>
        <Tabs.Content value="audit">
          <Card><CardContent className="pt-5">
            <ul className="space-y-3">
              {hist.data?.map((h, i) => (
                <li key={i} className="text-sm">
                  <p>{h.summary}</p>
                  <p className="text-xs text-muted">{new Date(h.at).toLocaleString()} · {h.action}</p>
                  {h.changes && <p className="mt-1 break-all text-xs text-muted">{Object.entries(h.changes).map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join(" · ")}</p>}
                </li>
              ))}
            </ul>
          </CardContent></Card>
        </Tabs.Content>
      </Tabs.Root>

      <TransferDialog open={transferOpen} onOpenChange={setTransferOpen} studentId={Number(id)} current={s.section_id} options={options} onDone={refresh} />
      <WithdrawDialog open={withdrawOpen} onOpenChange={setWithdrawOpen} studentId={Number(id)} onDone={refresh} />
      {certOpen && <IssueCertificateDialog initialType={s.status === "active" ? "bonafide" : "slc"}
        person={{ id: Number(id), name: s.full_name, detail: `${s.admission_no}${s.class_name ? ` · ${s.class_name} - ${s.section_name}` : ` · ${s.status}`}` }}
        onClose={() => { setCertOpen(false); qc.invalidateQueries({ queryKey: ["issued-docs"] }); }} />}
      <DocDialog open={docOpen} onOpenChange={setDocOpen} studentId={Number(id)} onDone={refresh} />
      <ConfirmDialog open={deleteOpen} onOpenChange={setDeleteOpen} danger title="Delete student record?" confirmLabel="Delete"
        message="The record is hidden from all lists but kept in the database for audit. Use Withdraw instead if the student is leaving the school."
        onConfirm={async () => {
          try { await api(`/students/${id}`, { method: "DELETE" }); toast.success("Student deleted"); qc.invalidateQueries({ queryKey: ["students"] }); nav("/students"); }
          catch (e) { toast.error(errMsg(e)); }
        }} />
    </>
  );
}

function TransferDialog({ open, onOpenChange, studentId, current, options, onDone }: any) {
  const [section, setSection] = useState("");
  const [reason, setReason] = useState("Section transfer");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="Transfer to another class/section" size="sm"
      footer={<Button loading={busy} disabled={!section} onClick={async () => {
        setBusy(true);
        try { await api(`/students/${studentId}/transfer`, { body: { section_id: Number(section), reason } }); toast.success("Transferred"); onDone(); onOpenChange(false); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Transfer</Button>}>
      <div className="grid gap-3">
        <Field label="New section"><Select value={section} onChange={(e) => setSection(e.target.value)}>
          <option value="">Select…</option>
          {options.filter((o: any) => o.id !== current).map((o: any) => <option key={o.id} value={o.id}>{o.label} ({o.section.student_count}/{o.section.capacity})</option>)}
        </Select></Field>
        <Field label="Reason"><Input value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
      </div>
    </Dialog>
  );
}

function WithdrawDialog({ open, onOpenChange, studentId, onDone }: any) {
  const [f, setF] = useState({ leaving_date: isoToday(), reason: "", status: "withdrawn", issue_slc: true });
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="Withdraw student" description="The student is removed from class lists; all records are kept." size="sm"
      footer={<Button variant="danger" loading={busy} disabled={f.reason.trim().length < 2} onClick={async () => {
        setBusy(true);
        try { const r = await api<any>(`/students/${studentId}/withdraw`, { body: f }); toast.success(r.slc_no ? `Withdrawn · SLC ${r.slc_no}` : "Withdrawn"); onDone(); onOpenChange(false); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Withdraw</Button>}>
      <div className="grid gap-3">
        <Field label="Type"><Select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}>
          <option value="withdrawn">Withdrawn</option><option value="transferred_out">Transferred to another school</option>
          <option value="graduated">Graduated / passed out</option><option value="alumni">Alumni</option>
        </Select></Field>
        <Field label="Leaving date"><Input type="date" value={f.leaving_date} max={isoToday()} onChange={(e) => setF({ ...f, leaving_date: e.target.value })} /></Field>
        <Field label="Reason" required><Textarea value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} /></Field>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={f.issue_slc} onChange={(e) => setF({ ...f, issue_slc: e.target.checked })} /> Issue a School Leaving Certificate number</label>
      </div>
    </Dialog>
  );
}

function DocDialog({ open, onOpenChange, studentId, onDone }: any) {
  const [type, setType] = useState("B-Form");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="Upload document" description="PDF, PNG or JPEG up to 5 MB" size="sm"
      footer={<Button loading={busy} disabled={!file} onClick={async () => {
        const fd = new FormData(); fd.append("doc_type", type); fd.append("file", file!);
        setBusy(true);
        try { await api(`/students/${studentId}/documents`, { form: fd }); toast.success("Uploaded"); onDone(); onOpenChange(false); setFile(null); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Upload</Button>}>
      <div className="grid gap-3">
        <Field label="Document type"><Select value={type} onChange={(e) => setType(e.target.value)}>
          {["B-Form", "Birth certificate", "Previous result", "Leaving certificate", "Medical", "Photograph", "Other"].map((t) => <option key={t}>{t}</option>)}
        </Select></Field>
        <Input type="file" accept=".pdf,.png,.jpg,.jpeg" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
      </div>
    </Dialog>
  );
}
