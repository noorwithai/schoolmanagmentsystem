import * as Tabs from "@radix-ui/react-tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, FileBadge, IdCard, Printer, RotateCcw, Save } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { CERT_LABEL, IssueCertificateDialog, PersonPicker } from "@/components/documents/IssueCertificateDialog";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Badge, Card, Field, Input, PageHeader, Select, Skeleton, Textarea } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg, useSectionOptions } from "@/lib/hooks";
import { fmtDate, isoToday } from "@/lib/utils";
import { tabCls } from "../exams/ExamDetailPage";

type Doc = { id: number; doc_type: string; title: string; serial_no: string; subject_type: string; subject_id: number; name: string | null; detail: string | null;
  issued_on: string; status: string; print_count: number; revoked_reason: string | null; verification_code: string; issued_by: string | null };

const pdf = (path: string, body?: unknown) => openFile(path, body ? { body } : {}).catch((e) => toast.error(errMsg(e)));

export default function DocumentsPage() {
  const { can } = useAuth();
  const [issuing, setIssuing] = useState(false);
  return (
    <>
      <PageHeader title="Documents & certificates" subtitle="Certificates with serial numbers and QR verification, ID cards, forms, notices and letters"
        actions={can("documents.print") && <Button onClick={() => setIssuing(true)}><FileBadge /> Issue certificate</Button>} />
      <Tabs.Root defaultValue="register">
        <Tabs.List className="mb-4 flex flex-wrap gap-1 border-b border-border">
          <Tabs.Trigger value="register" className={tabCls}>Issued register</Tabs.Trigger>
          {can("documents.print") && <Tabs.Trigger value="cards" className={tabCls}>ID cards</Tabs.Trigger>}
          {can("documents.print") && <Tabs.Trigger value="forms" className={tabCls}>Forms, notices & letters</Tabs.Trigger>}
          {can("settings.edit") && <Tabs.Trigger value="templates" className={tabCls}>Certificate templates</Tabs.Trigger>}
        </Tabs.List>
        <Tabs.Content value="register"><Register /></Tabs.Content>
        {can("documents.print") && <Tabs.Content value="cards"><IdCards /></Tabs.Content>}
        {can("documents.print") && <Tabs.Content value="forms"><Forms /></Tabs.Content>}
        {can("settings.edit") && <Tabs.Content value="templates"><Templates /></Tabs.Content>}
      </Tabs.Root>
      {issuing && <IssueCertificateDialog onClose={() => setIssuing(false)} />}
    </>
  );
}

function Register() {
  const { can, me } = useAuth();
  const qc = useQueryClient();
  const [type, setType] = useState("");
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [deb, setDeb] = useState("");
  const [page, setPage] = useState(1);
  const [revoke, setRevoke] = useState<Doc | null>(null);
  useEffect(() => { const t = setTimeout(() => { setDeb(q.trim()); setPage(1); }, 300); return () => clearTimeout(t); }, [q]);
  const params = new URLSearchParams({ page: String(page), page_size: "25", ...(type && { doc_type: type }), ...(status && { status }), ...(deb && { q: deb }) });
  const list = useQuery({ queryKey: ["issued-docs", params.toString()], queryFn: () => api<{ items: Doc[]; total: number }>(`/documents/issued?${params}`) });
  return (
    <>
      <div className="mb-3 flex flex-wrap gap-2">
        <Input className="w-64" placeholder="Name, admission no., serial or code" value={q} onChange={(e) => setQ(e.target.value)} />
        <Select aria-label="Document type" className="w-56" value={type} onChange={(e) => { setType(e.target.value); setPage(1); }}>
          <option value="">All documents</option>{Object.entries(CERT_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select>
        <Select aria-label="Status" className="w-36" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
          <option value="">Any status</option><option value="issued">Valid</option><option value="revoked">Revoked</option></Select>
      </div>
      <DataTable rows={list.data?.items ?? []} loading={list.isLoading} total={list.data?.total} page={page} onPage={setPage} pageSize={25} rowKey={(r) => r.id}
        empty="Nothing issued yet"
        columns={[
          { key: "s", header: "Serial", cell: (r: Doc) => <div><p className="num font-medium">{r.serial_no}</p><p className="text-xs text-muted">{CERT_LABEL[r.doc_type] ?? r.title}</p></div> },
          { key: "n", header: "Issued to", cell: (r: Doc) => <div><p>{r.name}</p><p className="text-xs text-muted">{r.detail}</p></div> },
          { key: "d", header: "Issued", cell: (r: Doc) => <div className="text-sm"><p className="num">{fmtDate(r.issued_on, me?.school.date_format)}</p><p className="text-xs text-muted">{r.issued_by ?? ""}</p></div> },
          { key: "p", header: "Prints", align: "right", cell: (r: Doc) => <span className="num text-muted">{r.print_count}</span> },
          { key: "st", header: "Status", cell: (r: Doc) => r.status === "issued" ? <Badge tone="success">Valid</Badge> : <Badge tone="danger" title={r.revoked_reason ?? ""}>Revoked</Badge> },
          { key: "a", header: "", align: "right", cell: (r: Doc) => (
            <div className="flex justify-end gap-1">
              {can("documents.print") && <Button size="icon-sm" variant="ghost" aria-label={`Print ${r.serial_no}`} title={r.print_count ? "Reprint (marked as duplicate)" : "Print"} onClick={async () => { await pdf(`/documents/issued/${r.id}/pdf`); qc.invalidateQueries({ queryKey: ["issued-docs"] }); }}>{r.print_count ? <RotateCcw /> : <Printer />}</Button>}
              {can("documents.approve") && r.status === "issued" && <Button size="icon-sm" variant="ghost" aria-label={`Revoke ${r.serial_no}`} onClick={() => setRevoke(r)}><Ban className="text-danger" /></Button>}
            </div>) },
        ]} />
      <ConfirmDialog open={!!revoke} onOpenChange={(o) => !o && setRevoke(null)} danger requireReason title={`Revoke ${revoke?.serial_no}?`} confirmLabel="Revoke"
        message="Scanning its QR code will then show that the document was revoked, with your reason. The record is kept; a new certificate can be issued."
        onConfirm={async (reason) => {
          try { await api(`/documents/issued/${revoke!.id}/revoke`, { body: { reason } }); toast.success("Document revoked"); qc.invalidateQueries({ queryKey: ["issued-docs"] }); }
          catch (e) { toast.error(errMsg(e)); throw e; }
        }} />
    </>
  );
}

function IdCards() {
  const { can } = useAuth();
  const sections = useSectionOptions();
  const [sectionId, setSectionId] = useState("");
  const [emp, setEmp] = useState<{ id: number; name: string; detail: string } | null>(null);
  const qc = useQueryClient();
  const cardsIssued = () => qc.invalidateQueries({ queryKey: ["issued-docs"] }); // printing adds cards to the register
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card className="p-4">
        <p className="mb-1 font-medium">Student ID cards</p>
        <p className="mb-3 text-sm text-muted">CR-80 size, ten per A4 sheet, with photo, class, roll number, emergency contact and a QR code. A student keeps the same card number for the session; reprints reuse it.</p>
        <div className="flex gap-2">
          <Select aria-label="Section" className="flex-1" value={sectionId} onChange={(e) => setSectionId(e.target.value)}>
            <option value="">Choose a section…</option>{sections.options.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}</Select>
          <Button disabled={!sectionId} onClick={() => pdf(`/documents/id-cards/students?section_id=${sectionId}`).then(cardsIssued)}><IdCard /> Print cards</Button>
        </div>
      </Card>
      {can("employees.view") && (
        <Card className="p-4">
          <p className="mb-1 font-medium">Employee ID cards</p>
          <p className="mb-3 text-sm text-muted">With photo, designation, employee number, CNIC and a QR code.</p>
          <div className="space-y-2">
            <PersonPicker kind="employee" value={emp} onChange={setEmp} />
            <div className="flex gap-2">
              <Button disabled={!emp} onClick={() => pdf(`/documents/id-cards/employees?employee_ids=${emp!.id}`).then(cardsIssued)}><IdCard /> Print card</Button>
              <Button variant="outline" onClick={() => pdf("/documents/id-cards/employees?all_active=true").then(cardsIssued)}><IdCard /> All active staff</Button>
            </div>
          </div>
        </Card>
      )}
    </div>
  );
}

function Forms() {
  const sections = useSectionOptions();
  const [student, setStudent] = useState<{ id: number; name: string; detail: string } | null>(null);
  const [ptm, setPtm] = useState({ section_id: "", meeting_date: isoToday(), time_text: "10:00 am – 12:00 pm", venue: "School hall", message: "Your presence is important to discuss your child's progress and the recent examination result." });
  const [letter, setLetter] = useState({ ref_no: "", on: isoToday(), to: "", subject: "", body: "" });
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card className="p-4">
        <p className="mb-1 font-medium">Admission form</p>
        <p className="mb-3 text-sm text-muted">Print a blank form for new applicants, or a filled form from a student's record for signatures.</p>
        <div className="space-y-2">
          <PersonPicker kind="student" value={student} onChange={setStudent} />
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => pdf("/documents/admission-form")}><Printer /> Blank form</Button>
            <Button disabled={!student} onClick={() => pdf(`/documents/admission-form?student_id=${student!.id}`)}><Printer /> Filled form</Button>
          </div>
        </div>
      </Card>
      <Card className="p-4">
        <p className="mb-1 font-medium">Parent-teacher meeting notice</p>
        <p className="mb-3 text-sm text-muted">One notice per student, two per page with a cut line.</p>
        <div className="grid gap-2 sm:grid-cols-2">
          <Field label="Section"><Select value={ptm.section_id} onChange={(e) => setPtm({ ...ptm, section_id: e.target.value })}>
            <option value="">Choose…</option>{sections.options.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}</Select></Field>
          <Field label="Date"><Input type="date" min={isoToday()} value={ptm.meeting_date} onChange={(e) => setPtm({ ...ptm, meeting_date: e.target.value })} /></Field>
          <Field label="Time"><Input maxLength={40} value={ptm.time_text} onChange={(e) => setPtm({ ...ptm, time_text: e.target.value })} /></Field>
          <Field label="Venue"><Input maxLength={80} value={ptm.venue} onChange={(e) => setPtm({ ...ptm, venue: e.target.value })} /></Field>
          <Field label="Message" className="sm:col-span-2"><Textarea rows={2} maxLength={800} value={ptm.message} onChange={(e) => setPtm({ ...ptm, message: e.target.value })} /></Field>
        </div>
        <Button className="mt-3" disabled={!ptm.section_id || ptm.time_text.length < 2 || ptm.venue.length < 2}
          onClick={() => pdf(`/documents/ptm-notice?${new URLSearchParams(ptm)}`)}><Printer /> Print notices</Button>
      </Card>
      <Card className="p-4 lg:col-span-2">
        <p className="mb-1 font-medium">Official letter</p>
        <p className="mb-3 text-sm text-muted">Printed on the school letterhead with the principal's signature and stamp. Leave everything blank for an empty letterhead sheet.</p>
        <div className="grid gap-2 sm:grid-cols-3">
          <Field label="Reference no."><Input maxLength={40} value={letter.ref_no} onChange={(e) => setLetter({ ...letter, ref_no: e.target.value })} /></Field>
          <Field label="Date"><Input type="date" value={letter.on} onChange={(e) => setLetter({ ...letter, on: e.target.value })} /></Field>
          <Field label="Subject"><Input maxLength={200} value={letter.subject} onChange={(e) => setLetter({ ...letter, subject: e.target.value })} /></Field>
          <Field label="To" className="sm:col-span-3"><Textarea rows={2} maxLength={300} value={letter.to} onChange={(e) => setLetter({ ...letter, to: e.target.value })} placeholder={"The District Education Officer\nLahore"} /></Field>
          <Field label="Letter text" className="sm:col-span-3" hint="Separate paragraphs with a blank line"><Textarea rows={6} maxLength={8000} value={letter.body} onChange={(e) => setLetter({ ...letter, body: e.target.value })} /></Field>
        </div>
        <div className="mt-3 flex gap-2">
          <Button onClick={() => pdf("/documents/letter", { ...letter, ref_no: letter.ref_no || null, to: letter.to || null, subject: letter.subject || null, body: letter.body || null, on: letter.on || null })}><Printer /> {letter.body ? "Print letter" : "Blank letterhead"}</Button>
        </div>
      </Card>
    </div>
  );
}

type Tpl = { doc_type: string; title: string; body: string; orientation: string; margin_mm: number; show_qr: boolean; show_stamp: boolean; show_signature: boolean; is_default: boolean };

function Templates() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["doc-templates"], queryFn: () => api<{ templates: Tpl[]; placeholders: Record<string, string[]> }>("/documents/templates") });
  const settings = useQuery({ queryKey: ["doc-settings"], queryFn: () => api<{ verification_base_url: string; effective_url: string }>("/documents/settings") });
  const [type, setType] = useState("slc");
  const [f, setF] = useState<Tpl | null>(null);
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { const t = q.data?.templates.find((x) => x.doc_type === type); if (t) setF(t); }, [q.data, type]);
  useEffect(() => { if (settings.data) setUrl(settings.data.verification_base_url); }, [settings.data]);
  if (!f || !q.data) return <Skeleton className="h-64" />;
  const ph = [...(type === "experience" ? q.data.placeholders.employee : q.data.placeholders.student), ...q.data.placeholders.common];
  const save = async (reset = false) => {
    setBusy(true);
    try {
      await api(`/documents/templates/${type}${reset ? "/reset" : ""}`, reset ? { body: {} } : { method: "PUT", body: { ...f, is_default: undefined, doc_type: undefined } });
      toast.success(reset ? "Default wording restored" : "Template saved"); qc.invalidateQueries({ queryKey: ["doc-templates"] });
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_18rem]">
      <Card className="p-4">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <Select aria-label="Certificate" className="w-64" value={type} onChange={(e) => setType(e.target.value)}>
            {q.data.templates.map((t) => <option key={t.doc_type} value={t.doc_type}>{CERT_LABEL[t.doc_type]}</option>)}</Select>
          {f.is_default ? <Badge>default wording</Badge> : <Badge tone="info">customised</Badge>}
        </div>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Title" className="sm:col-span-3"><Input maxLength={150} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
          <Field label="Wording" className="sm:col-span-3" hint="Use {placeholders} from the list; a blank line starts a new paragraph.">
            <Textarea rows={12} className="font-mono text-xs" value={f.body} onChange={(e) => setF({ ...f, body: e.target.value })} /></Field>
          <Field label="Orientation"><Select value={f.orientation} onChange={(e) => setF({ ...f, orientation: e.target.value })}><option value="portrait">A4 portrait</option><option value="landscape">A4 landscape</option></Select></Field>
          <Field label="Margins (mm)"><Input type="number" min="8" max="40" value={f.margin_mm} onChange={(e) => setF({ ...f, margin_mm: Number(e.target.value) })} /></Field>
          <div className="flex flex-col justify-end gap-1 pb-1 text-sm">
            <label className="flex items-center gap-2"><input type="checkbox" checked={f.show_qr} onChange={(e) => setF({ ...f, show_qr: e.target.checked })} /> QR verification</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={f.show_signature} onChange={(e) => setF({ ...f, show_signature: e.target.checked })} /> Principal signature</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={f.show_stamp} onChange={(e) => setF({ ...f, show_stamp: e.target.checked })} /> School stamp</label>
          </div>
        </div>
        <div className="mt-4 flex gap-2">
          <Button loading={busy} disabled={f.title.trim().length < 3 || f.body.trim().length < 20} onClick={() => save()}><Save /> Save template</Button>
          {!f.is_default && <Button variant="outline" disabled={busy} onClick={() => save(true)}><RotateCcw /> Restore default wording</Button>}
        </div>
        <p className="mt-2 text-xs text-muted">Certificates already issued keep the wording they were printed with.</p>
      </Card>
      <div className="space-y-4">
        <Card className="p-4">
          <p className="mb-2 text-sm font-medium">Placeholders</p>
          <div className="flex flex-wrap gap-1">{ph.map((p) => (
            <button key={p} type="button" className="rounded bg-surface-2 px-1.5 py-0.5 font-mono text-xs hover:text-primary" title="Copy" onClick={() => { navigator.clipboard?.writeText(`{${p}}`); toast.success(`{${p}} copied`); }}>{`{${p}}`}</button>))}</div>
        </Card>
        <Card className="p-4">
          <p className="mb-1 text-sm font-medium">QR verification address</p>
          <p className="mb-2 text-xs text-muted">QR codes open this address. Set the school's public web address if parents or other schools scan them outside the school network. Currently: <span className="font-mono">{settings.data?.effective_url}/verify/…</span></p>
          <Input placeholder="https://portal.example.edu.pk" value={url} onChange={(e) => setUrl(e.target.value)} />
          <Button size="sm" className="mt-2" variant="outline" onClick={async () => {
            try { await api("/documents/settings", { method: "PUT", body: { verification_base_url: url.trim() || null } }); toast.success("Saved; new prints use this address"); qc.invalidateQueries({ queryKey: ["doc-settings"] }); }
            catch (e) { toast.error(errMsg(e)); }
          }}>Save address</Button>
        </Card>
      </div>
    </div>
  );
}
