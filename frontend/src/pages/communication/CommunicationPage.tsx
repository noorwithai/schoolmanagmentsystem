import * as Tabs from "@radix-ui/react-tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Ban, CheckCheck, Download, Eye, Mail, MessageSquare, RefreshCw, RotateCcw, Send, Settings2, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Badge, Card, Empty, Field, Input, PageHeader, Select, StatCard, Textarea } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg, useClasses, useSectionOptions } from "@/lib/hooks";
import { fmtDate, titleCase } from "@/lib/utils";
import { tabCls } from "@/pages/exams/ExamDetailPage";
import { StudentPicker } from "@/pages/transport/TransportPage";

type Msg = { id: number; channel: string; recipient: string; recipient_name: string | null; subject: string | null; body: string; template_code: string | null;
  status: string; attempts: number; last_error: string | null; next_attempt_at: string | null; sent_at: string | null; created_at: string; related_type: string | null };
type Template = { code: string; language: string; title: string; body: string; is_active: boolean; is_custom: boolean; default_body: string | null; fields: string[] };

const STATUS_TONE: Record<string, "neutral" | "info" | "success" | "danger" | "warning"> = { queued: "info", sending: "warning", sent: "success", failed: "danger", cancelled: "neutral" };
const CHANNELS: Record<string, string> = { sms: "SMS", whatsapp: "WhatsApp", email: "Email" };
const TYPES: Record<string, string> = { absence_alert: "Absence alert", fee_reminder: "Fee reminder", fee_receipt: "Fee receipt", homework_diary: "Homework diary",
  result_published: "Result published", library_overdue: "Library overdue", announcement: "Announcement / notice" };
const STUDENT_FIELDS = ["student_name", "father_name", "class_name", "admission_no", "school_name"];
const STAFF_FIELDS = ["name", "designation", "school_name"];

/** SMS parts: 160 characters (70 when the text has Urdu or other non-GSM characters), longer texts split into 153 / 67. */
function smsParts(text: string) {
  const unicode = /[^\x00-\x7F£¥èéùìòÇØøÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ¤¡ÄÖÑÜ§¿äöñüà€]/.test(text);
  const [one, many] = unicode ? [70, 67] : [160, 153];
  return { len: text.length, unicode, parts: text.length <= one ? 1 : Math.ceil(text.length / many) };
}

function useCommRefresh() {
  const qc = useQueryClient();
  return () => ["comm-summary", "comm-outbox"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
}

export default function CommunicationPage() {
  const { can } = useAuth();
  const refresh = useCommRefresh();
  const s = useQuery({ queryKey: ["comm-summary"], queryFn: () => api<any>("/communication/summary"), refetchInterval: 30_000 });
  const [dispatching, setDispatching] = useState(false);
  const st = s.data?.by_status ?? {};
  const live = Object.entries(s.data?.configured ?? {}).filter(([, v]) => v).map(([k]) => CHANNELS[k]);
  return (
    <>
      <PageHeader title="Messages" subtitle="SMS, WhatsApp and email to parents and staff. Messages wait in the outbox until the sender delivers them."
        actions={can("communication.approve") && <Button variant="outline" loading={dispatching} onClick={async () => {
          setDispatching(true);
          try { const r = await api<any>("/communication/dispatch", { method: "POST" }); toast.success(`${r.sent} sent · ${r.retry} will retry · ${r.failed} failed`); refresh(); }
          catch (e) { toast.error(errMsg(e)); } finally { setDispatching(false); }
        }}><Send /> Send queued now</Button>} />
      {s.data && (!s.data.dispatch_enabled || live.length === 0) && (
        <div className="mb-4 flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-sm">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-600" />
          <span>{!s.data.dispatch_enabled ? "Automatic sending is off." : "No SMS, WhatsApp or email service is set up."} Messages stay queued; you can download them
            as Excel, send them from another program and then mark them as sent.{can("communication.approve") ? " Set up a service on the Settings tab." : ""}</span>
        </div>
      )}
      <div className="mb-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard loading={s.isLoading} label="Queued" value={st.queued ?? 0} icon={<MessageSquare />} tone="info" hint={st.sending ? `${st.sending} sending` : undefined} />
        <StatCard loading={s.isLoading} label="Sent today" value={s.data?.sent_today ?? 0} icon={<CheckCheck />} tone="success" hint={`${st.sent ?? 0} sent in all`} />
        <StatCard loading={s.isLoading} label="Failed" value={st.failed ?? 0} icon={<AlertTriangle />} tone={st.failed ? "danger" : "success"} />
        <StatCard loading={s.isLoading} label="Services" value={live.length ? live.join(", ") : "None"} icon={<Settings2 />} tone={live.length ? "primary" : "warning"}
          hint={s.data ? (s.data.dispatch_enabled ? "Automatic sending on" : "Automatic sending off") : undefined} />
      </div>
      <Tabs.Root defaultValue="outbox">
        <Tabs.List className="mb-4 flex gap-1 border-b border-border">
          <Tabs.Trigger value="outbox" className={tabCls}>Outbox</Tabs.Trigger>
          {can("communication.create") && <Tabs.Trigger value="compose" className={tabCls}>New message</Tabs.Trigger>}
          <Tabs.Trigger value="templates" className={tabCls}>Templates</Tabs.Trigger>
          {can("communication.approve") && <Tabs.Trigger value="settings" className={tabCls}>Settings</Tabs.Trigger>}
        </Tabs.List>
        <Tabs.Content value="outbox"><OutboxTab /></Tabs.Content>
        {can("communication.create") && <Tabs.Content value="compose"><ComposeTab /></Tabs.Content>}
        <Tabs.Content value="templates"><TemplatesTab /></Tabs.Content>
        {can("communication.approve") && <Tabs.Content value="settings"><SettingsTab /></Tabs.Content>}
      </Tabs.Root>
    </>
  );
}

// ---------------------------------------------------------------- outbox
function OutboxTab() {
  const { can } = useAuth();
  const refresh = useCommRefresh();
  const [f, setF] = useState({ status: "", channel: "", template: "", q: "" });
  const [page, setPage] = useState(1);
  const [sel, setSel] = useState<Set<number>>(new Set());
  const [open, setOpen] = useState<Msg | null>(null);
  const [confirm, setConfirm] = useState<"cancel" | "mark_sent" | null>(null);
  const params = new URLSearchParams({ page: String(page), ...Object.fromEntries(Object.entries(f).filter(([, v]) => v)) });
  const rows = useQuery({ queryKey: ["comm-outbox", params.toString()], queryFn: () => api<{ items: Msg[]; total: number }>(`/communication/outbox?${params}`), placeholderData: (p) => p });
  const upd = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => { setF({ ...f, [k]: e.target.value }); setPage(1); setSel(new Set()); };
  const items = rows.data?.items ?? [];
  const allOn = items.length > 0 && items.every((m) => sel.has(m.id));
  const toggle = (id: number) => { const n = new Set(sel); if (n.has(id)) n.delete(id); else n.add(id); setSel(n); };
  const bulk = async (action: string) => {
    try { const r = await api<any>("/communication/outbox/bulk", { body: { ids: [...sel], action } }); toast.success(`${r.changed} changed${r.skipped ? ` · ${r.skipped} skipped (wrong status)` : ""}`); setSel(new Set()); refresh(); }
    catch (e) { toast.error(errMsg(e)); }
  };
  const exportStatus = f.status === "failed" ? "failed" : "queued";
  return (
    <>
      <div className="mb-3 flex flex-wrap items-end gap-2">
        <Field label="Status"><Select className="w-36" value={f.status} onChange={upd("status")}><option value="">All</option>{Object.keys(STATUS_TONE).map((s) => <option key={s} value={s}>{titleCase(s)}</option>)}</Select></Field>
        <Field label="Channel"><Select className="w-36" value={f.channel} onChange={upd("channel")}><option value="">All</option>{Object.entries(CHANNELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
        <Field label="Type"><Select className="w-48" value={f.template} onChange={upd("template")}><option value="">All</option>{Object.entries(TYPES).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
        <Field label="Search"><Input className="w-56" placeholder="Number, name or text" value={f.q} onChange={upd("q")} /></Field>
        <Button className="ms-auto" variant="outline" onClick={() => openFile(`/communication/outbox/export.xlsx?status=${exportStatus}${f.channel ? `&channel=${f.channel}` : "&channel=sms"}`, { download: `messages-${exportStatus}.xlsx` }).catch((e) => toast.error(errMsg(e)))}>
          <Download /> {titleCase(exportStatus)} {f.channel ? CHANNELS[f.channel] : "SMS"} (Excel)</Button>
      </div>
      {sel.size > 0 && can("communication.create") && (
        <Card className="mb-3 flex flex-wrap items-center gap-2 p-2 text-sm">
          <span className="px-2 font-medium">{sel.size} selected</span>
          <Button size="sm" variant="soft" onClick={() => bulk("retry")}><RotateCcw /> Retry failed</Button>
          <Button size="sm" variant="soft" onClick={() => setConfirm("cancel")}><Ban /> Cancel</Button>
          {can("communication.approve") && <Button size="sm" variant="soft" onClick={() => setConfirm("mark_sent")}><CheckCheck /> Mark as sent</Button>}
          <Button size="sm" variant="ghost" className="ms-auto" onClick={() => setSel(new Set())}><X /> Clear</Button>
        </Card>
      )}
      <DataTable rows={items} loading={rows.isLoading} rowKey={(r) => r.id} total={rows.data?.total} page={page} onPage={(p) => { setPage(p); setSel(new Set()); }} pageSize={50} dense onRowClick={setOpen}
        empty={<Empty icon={<MessageSquare />} title="No messages" hint="Absence alerts, fee reminders, notices and other messages appear here." />}
        columns={[
          ...(can("communication.create") ? [{ key: "sel", header: <input type="checkbox" aria-label="Select all on this page" checked={allOn} onChange={() => setSel(allOn ? new Set() : new Set(items.map((m) => m.id)))} />,
            cell: (r: Msg) => <input type="checkbox" aria-label={`Select message ${r.id}`} checked={sel.has(r.id)} onClick={(e) => e.stopPropagation()} onChange={() => toggle(r.id)} /> }] : []),
          { key: "w", header: "To", cell: (r) => <div><p className="font-medium">{r.recipient_name ?? r.recipient}</p><p className="num text-xs text-muted">{r.recipient_name ? r.recipient : ""}</p></div> },
          { key: "c", header: "Channel", cell: (r) => CHANNELS[r.channel] ?? r.channel },
          { key: "b", header: "Message", cell: (r) => <div className="max-w-md"><p className="truncate">{r.body}</p><p className="text-xs text-muted">{TYPES[r.template_code ?? ""] ?? titleCase(r.template_code ?? "message")}</p></div> },
          { key: "s", header: "Status", cell: (r) => <div><Badge tone={STATUS_TONE[r.status]}>{r.status}</Badge>{r.last_error && r.status !== "sent" && <p className="max-w-56 truncate text-xs text-danger" title={r.last_error}>{r.last_error}</p>}</div> },
          { key: "t", header: "Queued", cell: (r) => <div className="text-xs"><p>{fmtDate(r.created_at)}</p>{r.sent_at && <p className="text-muted">sent {fmtDate(r.sent_at)}</p>}{r.attempts > 0 && r.status !== "sent" && <p className="text-muted">{r.attempts} attempt(s)</p>}</div> },
        ]} />
      {open && <Dialog open onOpenChange={(o) => !o && setOpen(null)} title={`${CHANNELS[open.channel]} to ${open.recipient_name ?? open.recipient}`} description={`${open.recipient} · ${TYPES[open.template_code ?? ""] ?? "Message"}`}>
        {open.subject && <p className="mb-2 text-sm"><b>Subject:</b> {open.subject}</p>}
        <p className="whitespace-pre-wrap rounded-lg bg-surface-2 p-3 text-sm" dir="auto">{open.body}</p>
        <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-sm">
          <dt className="text-muted">Status</dt><dd><Badge tone={STATUS_TONE[open.status]}>{open.status}</Badge></dd>
          <dt className="text-muted">Attempts</dt><dd>{open.attempts}</dd>
          <dt className="text-muted">Queued</dt><dd>{new Date(open.created_at).toLocaleString("en-PK")}</dd>
          {open.sent_at && <><dt className="text-muted">Sent</dt><dd>{new Date(open.sent_at).toLocaleString("en-PK")}</dd></>}
          {open.next_attempt_at && open.status === "queued" && <><dt className="text-muted">Next try</dt><dd>{new Date(open.next_attempt_at).toLocaleString("en-PK")}</dd></>}
          {open.last_error && <><dt className="text-muted">Last error</dt><dd className="text-danger">{open.last_error}</dd></>}
        </dl>
      </Dialog>}
      <ConfirmDialog open={confirm !== null} onOpenChange={(o) => !o && setConfirm(null)} danger={confirm === "cancel"}
        title={confirm === "cancel" ? `Cancel ${sel.size} message(s)?` : `Mark ${sel.size} message(s) as sent?`}
        message={confirm === "cancel" ? "Queued and failed messages will not be sent. You can retry them later." : "Use this after sending them from another program (for example from the downloaded Excel sheet). The app will not send them again."}
        confirmLabel={confirm === "cancel" ? "Cancel messages" : "Mark as sent"} onConfirm={async () => { await bulk(confirm!); setConfirm(null); }} />
    </>
  );
}

// ---------------------------------------------------------------- compose
function ComposeTab() {
  const { can } = useAuth();
  const refresh = useCommRefresh();
  const classes = useClasses();
  const sections = useSectionOptions();
  const routes = useQuery({ queryKey: ["tr-routes"], queryFn: () => api<any[]>("/transport/routes"), enabled: can("transport.view") });
  const [type, setType] = useState("sections");
  const [ids, setIds] = useState<number[]>([]);
  const [students, setStudents] = useState<any[]>([]);
  const [staffType, setStaffType] = useState("");
  const [numbers, setNumbers] = useState("");
  const [channel, setChannel] = useState("auto");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [preview, setPreview] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const fields = type === "staff" ? STAFF_FIELDS : type === "numbers" ? ["school_name"] : STUDENT_FIELDS;
  const audience = { type, ids: type === "students" ? students.map((s) => s.id) : type === "staff" ? [] : ids,
    numbers: type === "numbers" ? numbers.split(/[\n,;]+/).map((n) => n.trim()).filter(Boolean) : [], staff_type: type === "staff" && staffType ? staffType : null };
  const payload = { audience, channel: type === "numbers" && channel === "auto" ? "sms" : channel, subject: subject || null, body };
  const needsApprove = type === "all_students" || type === "staff";
  const reset = () => setPreview(null);
  const toggleId = (id: number) => { setIds(ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]); reset(); };
  const p = smsParts(body);
  const doPreview = async () => {
    setBusy(true);
    try { setPreview(await api("/communication/compose/preview", { body: payload })); } catch (e) { toast.error(errMsg(e)); setPreview(null); } finally { setBusy(false); }
  };
  return (
    <div className="grid gap-4 xl:grid-cols-[1fr_380px]">
      <Card className="space-y-4 p-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Send to">
            <Select value={type} onChange={(e) => { setType(e.target.value); setIds([]); reset(); if (e.target.value === "numbers" && channel === "auto") setChannel("sms"); }}>
              <option value="sections">Parents of selected classes / sections</option>
              <option value="classes">Parents of whole classes</option>
              {can("transport.view") && <option value="route">Parents of a transport route</option>}
              <option value="students">Parents of selected students</option>
              {can("communication.approve") && <option value="all_students">Parents of all students</option>}
              {can("communication.approve") && <option value="staff">Staff</option>}
              <option value="numbers">Typed numbers / addresses</option>
            </Select>
          </Field>
          <Field label="Channel" hint={channel === "auto" ? "Each guardian's preferred channel (WhatsApp / SMS / email)" : undefined}>
            <Select value={channel} onChange={(e) => { setChannel(e.target.value); reset(); }}>
              {type !== "numbers" && type !== "staff" && <option value="auto">Guardian's preference</option>}
              {Object.entries(CHANNELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </Select>
          </Field>
        </div>
        {type === "sections" && <Picker options={sections.options.map((o) => ({ id: o.id, label: o.label }))} ids={ids} toggle={toggleId} setIds={(v) => { setIds(v); reset(); }} />}
        {type === "classes" && <Picker options={(classes.data ?? []).filter((c) => c.is_active).map((c) => ({ id: c.id, label: c.name }))} ids={ids} toggle={toggleId} setIds={(v) => { setIds(v); reset(); }} />}
        {type === "route" && <Picker options={(routes.data ?? []).filter((r) => r.is_active).map((r) => ({ id: r.id, label: `${r.name} (${r.riders})` }))} ids={ids} toggle={toggleId} setIds={(v) => { setIds(v); reset(); }} />}
        {type === "students" && <div className="space-y-2">
          <StudentPicker value={null} onChange={(s) => { if (s && !students.some((x) => x.id === s.id)) { setStudents([...students, s]); reset(); } }} />
          <div className="flex flex-wrap gap-1">{students.map((s) => <Badge key={s.id} tone="primary">{s.full_name}<button aria-label={`Remove ${s.full_name}`} onClick={() => { setStudents(students.filter((x) => x.id !== s.id)); reset(); }}><X className="size-3" /></button></Badge>)}</div>
        </div>}
        {type === "staff" && <Field label="Which staff"><Select value={staffType} onChange={(e) => { setStaffType(e.target.value); reset(); }}><option value="">All active staff</option><option value="teaching">Teaching staff</option><option value="non_teaching">Non-teaching staff</option></Select></Field>}
        {type === "numbers" && <Field label={channel === "email" ? "Email addresses" : "Phone numbers"} hint="One per line, or separated by commas"><Textarea className="min-h-20" value={numbers} onChange={(e) => { setNumbers(e.target.value); reset(); }} placeholder={channel === "email" ? "parent@example.com" : "0300-1234567"} /></Field>}
        {channel === "email" && <Field label="Email subject"><Input value={subject} onChange={(e) => setSubject(e.target.value)} placeholder="Notice from the school" /></Field>}
        <Field label="Message" required>
          <Textarea className="min-h-36" dir="auto" value={body} maxLength={2000} onChange={(e) => { setBody(e.target.value); reset(); }}
            placeholder="Dear parent, the school will remain closed on Friday due to … — {school_name}" />
        </Field>
        <div className="flex flex-wrap items-center gap-1 text-xs">
          <span className="text-muted">Insert:</span>
          {fields.map((k) => <button key={k} className="rounded-md bg-surface-2 px-2 py-0.5 font-mono hover:bg-primary-soft" onClick={() => { setBody(`${body}{${k}}`); reset(); }}>{`{${k}}`}</button>)}
          <span className="ms-auto text-muted">{p.len} characters{channel !== "email" && ` · ${p.parts} SMS part${p.parts > 1 ? "s" : ""}${p.unicode ? " (Urdu)" : ""}`}</span>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" loading={busy && !confirm} disabled={body.trim().length < 3} onClick={doPreview}><Eye /> Preview</Button>
          <Button disabled={!preview || preview.count === 0 || preview.too_many} onClick={() => setConfirm(true)}><Send /> Queue {preview?.count ?? ""} message{preview?.count === 1 ? "" : "s"}</Button>
        </div>
      </Card>
      <div>
        {!preview && <Card className="p-4 text-sm text-muted">Press <b>Preview</b> to see how many people will receive the message and how it reads.
          {needsApprove && " Messages to the whole school or all staff need approval rights."}</Card>}
        {preview && <Card className="space-y-3 p-4 text-sm">
          <p className="text-lg font-semibold">{preview.count} message{preview.count === 1 ? "" : "s"}</p>
          <p className="text-muted">{Object.entries(preview.by_channel).map(([k, n]) => `${n} ${CHANNELS[k]}`).join(" · ") || "Nobody in this audience can be reached on this channel."}</p>
          {preview.too_many && <p className="text-danger">That is more than 3,000 messages. Send to fewer people at a time.</p>}
          {preview.unconfigured.length > 0 && <p className="flex gap-1 text-amber-700 dark:text-amber-400"><AlertTriangle className="size-4 shrink-0" />{preview.unconfigured.map((c: string) => CHANNELS[c]).join(", ")} is not set up — these will wait in the outbox.</p>}
          {preview.samples.map((m: any, i: number) => <div key={i} className="rounded-lg border border-border p-2">
            <p className="mb-1 text-xs text-muted">{CHANNELS[m.channel]} · {m.name ? `${m.name} · ` : ""}<span className="num">{m.recipient}</span></p>
            <p className="whitespace-pre-wrap" dir="auto">{m.body}</p></div>)}
          {preview.count > preview.samples.length && <p className="text-xs text-muted">…and {preview.count - preview.samples.length} more</p>}
        </Card>}
      </div>
      <ConfirmDialog open={confirm} onOpenChange={setConfirm} title={`Queue ${preview?.count} message(s)?`} confirmLabel="Queue messages"
        message="They go to the outbox and are sent by the configured services. Queued messages can still be cancelled from the outbox."
        onConfirm={async () => {
          try { const r = await api<any>("/communication/compose", { body: payload }); toast.success(`${r.queued} message(s) queued`); setBody(""); setSubject(""); setPreview(null); setConfirm(false); refresh(); }
          catch (e) { toast.error(errMsg(e)); }
        }} />
    </div>
  );
}

function Picker({ options, ids, toggle, setIds }: { options: { id: number; label: string }[]; ids: number[]; toggle: (id: number) => void; setIds: (v: number[]) => void }) {
  if (!options.length) return <p className="text-sm text-muted">Nothing to choose from.</p>;
  return (
    <div>
      <div className="mb-1 flex gap-2 text-xs"><button className="text-primary hover:underline" onClick={() => setIds(options.map((o) => o.id))}>Select all</button><button className="text-primary hover:underline" onClick={() => setIds([])}>None</button><span className="ms-auto text-muted">{ids.length} selected</span></div>
      <div className="grid max-h-56 gap-1 overflow-y-auto rounded-lg border border-border p-2 sm:grid-cols-3">
        {options.map((o) => <label key={o.id} className="flex items-center gap-2 rounded px-1 py-0.5 text-sm hover:bg-surface-2"><input type="checkbox" checked={ids.includes(o.id)} onChange={() => toggle(o.id)} />{o.label}</label>)}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- templates
function TemplatesTab() {
  const { can } = useAuth();
  const t = useQuery({ queryKey: ["comm-templates"], queryFn: () => api<Template[]>("/communication/templates") });
  const [edit, setEdit] = useState<Template | null>(null);
  return (
    <>
      <p className="mb-3 text-sm text-muted">The wording of automatic messages. Words in {"{braces}"} are filled in for each person. Urdu versions are used for guardians who prefer Urdu.</p>
      <DataTable rows={t.data} loading={t.isLoading} rowKey={(r) => `${r.code}-${r.language}`} onRowClick={can("communication.approve") ? setEdit : undefined} pageSize={50}
        columns={[
          { key: "c", header: "Message", cell: (r) => <div><p className="font-medium">{TYPES[r.code] ?? titleCase(r.code)}</p><p className="text-xs text-muted">{r.language === "ur" ? "Urdu" : "English"}</p></div> },
          { key: "b", header: "Text", cell: (r) => <p className="max-w-xl truncate" dir="auto">{r.body}</p> },
          { key: "s", header: "", cell: (r) => <div className="flex gap-1">{r.is_custom && <Badge tone="primary">edited</Badge>}{!r.is_active && <Badge>off</Badge>}</div> },
        ]} />
      {edit && <TemplateDialog t={edit} onClose={() => setEdit(null)} />}
    </>
  );
}

function TemplateDialog({ t, onClose }: { t: Template; onClose: () => void }) {
  const qc = useQueryClient();
  const [f, setF] = useState({ title: t.title, body: t.body, is_active: t.is_active });
  const [busy, setBusy] = useState(false);
  const fields = [...new Set([...t.fields, "school_name"])];
  const done = () => { qc.invalidateQueries({ queryKey: ["comm-templates"] }); onClose(); };
  const url = `/communication/templates/${t.code}/${t.language}`;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="lg" title={`${TYPES[t.code] ?? titleCase(t.code)} (${t.language === "ur" ? "Urdu" : "English"})`}
      footer={<>
        {t.is_custom && <Button variant="ghost" className="me-auto" onClick={async () => { try { await api(url, { method: "DELETE" }); toast.success("Back to the standard wording"); done(); } catch (e) { toast.error(errMsg(e)); } }}><RefreshCw /> Use standard wording</Button>}
        <Button variant="outline" onClick={onClose}>Cancel</Button>
        <Button loading={busy} disabled={f.body.trim().length < 3 || f.title.trim().length < 2} onClick={async () => {
          setBusy(true);
          try { await api(url, { method: "PUT", body: f }); toast.success("Template saved"); done(); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
        }}>Save</Button>
      </>}>
      <div className="space-y-3">
        <Field label="Title"><Input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
        <Field label="Message"><Textarea className="min-h-32" dir="auto" value={f.body} onChange={(e) => setF({ ...f, body: e.target.value })} /></Field>
        <div className="flex flex-wrap gap-1 text-xs"><span className="text-muted">Available:</span>{fields.map((k) => <button key={k} className="rounded-md bg-surface-2 px-2 py-0.5 font-mono hover:bg-primary-soft" onClick={() => setF({ ...f, body: `${f.body}{${k}}` })}>{`{${k}}`}</button>)}</div>
        {t.default_body && t.is_custom && <p className="text-xs text-muted" dir="auto">Standard wording: {t.default_body}</p>}
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> Send this message</label>
      </div>
    </Dialog>
  );
}

// ---------------------------------------------------------------- settings
const SECRETS: Record<string, string> = { sms: "auth_header", whatsapp: "access_token", email: "password" };

function SettingsTab() {
  const qc = useQueryClient();
  const s = useQuery({ queryKey: ["comm-settings"], queryFn: () => api<any>("/communication/settings") });
  if (!s.data) return <p className="text-sm text-muted">Loading…</p>;
  return <SettingsForm initial={s.data} onSaved={(d) => { qc.setQueryData(["comm-settings"], d); qc.invalidateQueries({ queryKey: ["comm-summary"] }); }} />;
}

function SettingsForm({ initial, onSaved }: { initial: any; onSaved: (d: any) => void }) {
  const strip = (ch: string) => { const { [`${SECRETS[ch]}_set`]: _, ...rest } = initial[ch]; return { ...rest, [SECRETS[ch]]: null as string | null }; };
  const [enabled, setEnabled] = useState<boolean>(initial.enabled);
  const [c, setC] = useState<Record<string, any>>({ sms: strip("sms"), whatsapp: strip("whatsapp"), email: strip("email") });
  const [busy, setBusy] = useState(false);
  const [test, setTest] = useState({ channel: "sms", to: "" });
  const [testing, setTesting] = useState(false);
  const set = (ch: string, k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
    setC({ ...c, [ch]: { ...c[ch], [k]: k === "port" ? Number(e.target.value) : e.target.value } });
  const secret = (ch: string, label: string) => {
    const k = SECRETS[ch];
    const saved = initial[ch][`${k}_set`];
    return (
      <Field label={label} hint={saved ? (c[ch][k] === "" ? "Will be removed when you save" : "Saved — leave empty to keep it") : undefined}>
        <div className="flex gap-2">
          <Input type="password" aria-label={label} autoComplete="new-password" value={c[ch][k] ?? ""} placeholder={saved ? "••••••••" : ""} onChange={(e) => setC({ ...c, [ch]: { ...c[ch], [k]: e.target.value || null } })} />
          {saved && <Button variant="ghost" size="sm" onClick={() => setC({ ...c, [ch]: { ...c[ch], [k]: "" } })}>Remove</Button>}
        </div>
      </Field>
    );
  };
  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-center gap-3 p-4">
        <label className="flex items-center gap-2 text-sm font-medium"><input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /> Send queued messages automatically</label>
        <p className="text-xs text-muted">When on, the server sends queued messages every 30 seconds through the services below. Failed messages are retried up to 5 times.</p>
      </Card>
      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="space-y-3 p-4">
          <h3 className="flex items-center gap-2 font-semibold"><MessageSquare className="size-4" /> SMS gateway</h3>
          <Field label="Service"><Select value={c.sms.provider} onChange={set("sms", "provider")}><option value="none">Not set up</option><option value="http">HTTP SMS gateway</option></Select></Field>
          {c.sms.provider === "http" && <>
            <Field label="Gateway address (URL)" hint="Use {to}, {to_local} and {message}; e.g. https://sms.example.pk/send?user=…&to={to}&text={message}"><Input value={c.sms.url} onChange={set("sms", "url")} /></Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Method"><Select value={c.sms.method} onChange={set("sms", "method")}><option>GET</option><option>POST</option></Select></Field>
              <Field label="Country code"><Input value={c.sms.country_code} onChange={set("sms", "country_code")} /></Field>
            </div>
            {c.sms.method === "POST" && <>
              <Field label="Body format"><Select value={c.sms.body_format} onChange={set("sms", "body_format")}><option value="json">JSON</option><option value="form">Form</option></Select></Field>
              <Field label="Request body" hint='e.g. {"to": "{to}", "text": "{message}"}'><Textarea className="min-h-16 font-mono text-xs" value={c.sms.body} onChange={set("sms", "body")} /></Field>
            </>}
            {secret("sms", "Authorization header (optional)")}
            <Field label="Success text (optional)" hint="If set, a reply without this text counts as failed"><Input value={c.sms.success_text} onChange={set("sms", "success_text")} /></Field>
          </>}
        </Card>
        <Card className="space-y-3 p-4">
          <h3 className="flex items-center gap-2 font-semibold"><MessageSquare className="size-4" /> WhatsApp</h3>
          <Field label="Service"><Select value={c.whatsapp.provider} onChange={set("whatsapp", "provider")}><option value="none">Not set up</option><option value="meta">WhatsApp Business Cloud API (Meta)</option></Select></Field>
          {c.whatsapp.provider === "meta" && <>
            <Field label="Phone number ID"><Input value={c.whatsapp.phone_number_id} onChange={set("whatsapp", "phone_number_id")} /></Field>
            {secret("whatsapp", "Access token")}
            <div className="grid grid-cols-2 gap-2">
              <Field label="API version"><Input value={c.whatsapp.api_version} onChange={set("whatsapp", "api_version")} /></Field>
              <Field label="Country code"><Input value={c.whatsapp.country_code} onChange={set("whatsapp", "country_code")} /></Field>
            </div>
            <p className="text-xs text-muted">Free-form text reaches a parent only within 24 hours of their last message to the school number; otherwise WhatsApp rejects it and the message is marked failed.</p>
          </>}
        </Card>
        <Card className="space-y-3 p-4">
          <h3 className="flex items-center gap-2 font-semibold"><Mail className="size-4" /> Email (SMTP)</h3>
          <Field label="Service"><Select value={c.email.provider} onChange={set("email", "provider")}><option value="none">Not set up</option><option value="smtp">SMTP server</option></Select></Field>
          {c.email.provider === "smtp" && <>
            <div className="grid grid-cols-[1fr_90px] gap-2">
              <Field label="Server"><Input value={c.email.host} onChange={set("email", "host")} placeholder="smtp.gmail.com" /></Field>
              <Field label="Port"><Input type="number" value={c.email.port} onChange={set("email", "port")} /></Field>
            </div>
            <Field label="Security"><Select value={c.email.security} onChange={set("email", "security")}><option value="starttls">STARTTLS</option><option value="ssl">SSL/TLS</option><option value="none">None</option></Select></Field>
            <Field label="Username"><Input value={c.email.username} onChange={set("email", "username")} autoComplete="off" /></Field>
            {secret("email", "Password")}
            <Field label="From address"><Input value={c.email.from_address} onChange={set("email", "from_address")} /></Field>
            <Field label="From name"><Input value={c.email.from_name} onChange={set("email", "from_name")} /></Field>
          </>}
        </Card>
      </div>
      <div className="flex justify-end">
        <Button loading={busy} onClick={async () => {
          setBusy(true);
          try { const d = await api<any>("/communication/settings", { method: "PUT", body: { enabled, ...c } }); toast.success("Settings saved"); onSaved(d); }
          catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
        }}>Save settings</Button>
      </div>
      <Card className="flex flex-wrap items-end gap-2 p-4">
        <Field label="Send a test"><Select className="w-36" value={test.channel} onChange={(e) => setTest({ ...test, channel: e.target.value })}>{Object.entries(CHANNELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
        <Field label={test.channel === "email" ? "Email address" : "Phone number"}><Input className="w-64" value={test.to} onChange={(e) => setTest({ ...test, to: e.target.value })} /></Field>
        <Button variant="outline" loading={testing} disabled={test.to.trim().length < 5} onClick={async () => {
          setTesting(true);
          try { const r = await api<any>("/communication/settings/test", { body: test }); if (r.ok) toast.success("Test message sent"); else toast.error(r.error); }
          catch (e) { toast.error(errMsg(e)); } finally { setTesting(false); }
        }}><Send /> Send test</Button>
        <p className="text-xs text-muted">Uses the saved settings — save first.</p>
      </Card>
    </div>
  );
}
