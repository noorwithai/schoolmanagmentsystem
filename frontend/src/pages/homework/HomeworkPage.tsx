import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ClipboardCheck, Download, Paperclip, Pencil, Plus, Printer, Send, Trash2, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, Empty, Field, Input, PageHeader, Select, Skeleton, Textarea } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useSubjects } from "@/lib/exams";
import { errMsg, useClasses, useSectionOptions } from "@/lib/hooks";
import { addDays } from "@/lib/staff";
import { cn, fmtDate, isoToday } from "@/lib/utils";

type HW = {
  id: number; section_id: number; section: string; subject_id: number | null; subject: string | null; kind: string; kind_label: string;
  title: string; details: string; language: "en" | "ur"; assigned_on: string; due_date: string | null; requires_submission: boolean;
  teacher: string | null; notified_at: string | null; attachments: { id: number; original_name: string; size_bytes: number }[];
  checked: number; can_edit: boolean;
};
const KINDS: [string, string][] = [["homework", "Homework"], ["classwork", "Classwork"], ["holiday", "Holiday homework"], ["weekly_plan", "Weekly plan"], ["monthly_plan", "Monthly plan"]];
const KIND_TONE: Record<string, "primary" | "neutral" | "info" | "warning" | "success"> = { homework: "primary", classwork: "neutral", holiday: "warning", weekly_plan: "info", monthly_plan: "info" };
const STATUSES: [string, string][] = [["submitted", "Submitted"], ["late", "Late"], ["incomplete", "Incomplete"], ["not_submitted", "Not submitted"], ["excused", "Excused"]];

export default function HomeworkPage() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const sections = useSectionOptions();
  const [section, setSection] = useState("");
  const [day, setDay] = useState(isoToday());
  const [range, setRange] = useState<"day" | "week" | "all">("day");
  const [kind, setKind] = useState("");
  const [edit, setEdit] = useState<Partial<HW> | null>(null);
  const [check, setCheck] = useState<HW | null>(null);
  const [del, setDel] = useState<HW | null>(null);
  const [send, setSend] = useState(false);
  const from = range === "day" ? day : range === "week" ? addDays(day, -6) : "";
  const list = useQuery({
    queryKey: ["homework", section, day, range, kind],
    queryFn: () => api<{ items: HW[]; total: number }>(`/homework?page_size=200${section ? `&section_id=${section}` : ""}${kind ? `&kind=${kind}` : ""}${from ? `&date_from=${from}&date_to=${day}` : ""}`),
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["homework"] });
  const items = list.data?.items ?? [];
  const sec = sections.options.find((o) => String(o.id) === section);
  return (
    <>
      <PageHeader title="Homework & diary" subtitle="Daily homework, classwork, plans and holiday work. Print the diary or send it to parents."
        actions={<>
          {section && can("homework.print") && <Button variant="outline" onClick={() => openFile(`/homework/diary/pdf?section_id=${section}&date_from=${range === "week" ? addDays(day, -6) : day}&date_to=${day}`).catch((e) => toast.error(errMsg(e)))}><Printer /> Print diary</Button>}
          {section && can("homework.edit") && range === "day" && <Button variant="outline" onClick={() => setSend(true)}><Send /> Send to parents</Button>}
          {can("homework.create") && <Button onClick={() => setEdit({ section_id: section ? Number(section) : undefined, kind: "homework", language: "en", assigned_on: day, due_date: addDays(day, 1), requires_submission: true })}><Plus /> Add</Button>}
        </>} />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Select className="w-52" value={section} onChange={(e) => setSection(e.target.value)} aria-label="Class">
          <option value="">All classes</option>
          {sections.options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
        </Select>
        <Input type="date" className="w-44" value={day} onChange={(e) => setDay(e.target.value)} aria-label="Date" />
        <div className="flex rounded-lg border border-border p-0.5" role="group" aria-label="Period">
          {(["day", "week", "all"] as const).map((r) => (
            <button key={r} type="button" aria-pressed={range === r} onClick={() => setRange(r)} className={cn("rounded-md px-3 py-1 text-sm", range === r ? "bg-primary text-primary-fg" : "text-muted hover:bg-surface-2")}>
              {r === "day" ? "That day" : r === "week" ? "Last 7 days" : "Whole session"}
            </button>
          ))}
        </div>
        <Select className="w-44" value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Type"><option value="">All types</option>{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select>
      </div>
      {list.isLoading ? <Skeleton className="h-48" /> : items.length === 0 ? (
        <Card><Empty title="Nothing recorded" hint={range === "day" ? `No homework or plans for ${fmtDate(day)}${sec ? ` in ${sec.label}` : ""}.` : "Try another class or period."} /></Card>
      ) : (
        <div className="grid gap-3 lg:grid-cols-2">
          {items.map((h) => (
            <Card key={h.id}>
              <CardContent className="pt-4">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge tone={KIND_TONE[h.kind]}>{h.kind_label}</Badge>
                      <span className="text-sm font-medium">{h.subject ?? "General"}</span>
                      <span className="text-xs text-muted">· {h.section}</span>
                      {h.notified_at && <Badge tone="success">Sent to parents</Badge>}
                    </div>
                    <p className={cn("mt-1.5 font-semibold", h.language === "ur" && "text-right text-lg")} dir={h.language === "ur" ? "rtl" : undefined} lang={h.language === "ur" ? "ur" : undefined}>{h.title}</p>
                  </div>
                  <div className="flex gap-1">
                    {h.requires_submission && h.can_edit && <Button size="sm" variant="soft" onClick={() => setCheck(h)}><ClipboardCheck /> Check{h.checked ? ` (${h.checked})` : ""}</Button>}
                    {h.can_edit && <Button size="icon-sm" variant="ghost" aria-label={`Edit ${h.title}`} onClick={() => setEdit(h)}><Pencil /></Button>}
                    {(h.can_edit || can("homework.delete")) && <Button size="icon-sm" variant="ghost" aria-label={`Delete ${h.title}`} onClick={() => setDel(h)}><Trash2 className="text-danger" /></Button>}
                  </div>
                </div>
                <p className={cn("mt-1 whitespace-pre-line text-sm", h.language === "ur" && "text-right text-base leading-8")} dir={h.language === "ur" ? "rtl" : undefined} lang={h.language === "ur" ? "ur" : undefined}>{h.details}</p>
                <p className="mt-2 text-xs text-muted">
                  {fmtDate(h.assigned_on)}{h.due_date && <> → {h.kind.endsWith("plan") || h.kind === "holiday" ? "until" : "due"} {fmtDate(h.due_date)}</>}
                  {h.teacher && ` · ${h.teacher}`}
                </p>
                {h.attachments.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-2">
                    {h.attachments.map((a) => (
                      <button key={a.id} type="button" className="flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs hover:bg-surface-2" onClick={() => openFile(`/homework/${h.id}/attachments/${a.id}`).catch((e) => toast.error(errMsg(e)))}>
                        <Download className="size-3" />{a.original_name}
                      </button>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>
          ))}
        </div>
      )}
      {edit && <HomeworkDialog value={edit} onClose={() => setEdit(null)} onDone={refresh} />}
      {check && <SubmissionsDialog hw={check} onClose={() => setCheck(null)} onDone={refresh} />}
      <ConfirmDialog open={!!del} onOpenChange={(o) => !o && setDel(null)} danger title="Delete" confirmLabel="Delete"
        message={del && `Delete “${del.title}” with its attachments and checking record?`}
        onConfirm={async () => {
          try { await api(`/homework/${del!.id}`, { method: "DELETE" }); toast.success("Deleted"); refresh(); }
          catch (e) { toast.error(errMsg(e)); throw e; }
        }} />
      <ConfirmDialog open={send} onOpenChange={setSend} title={`Send ${fmtDate(day)} diary`} confirmLabel="Queue messages"
        message={`The day's homework for ${sec?.label} is sent to each student's parents by SMS or WhatsApp, as they consented. A parent gets each day's diary only once.`}
        onConfirm={async () => {
          try { const r = await api<{ queued: number }>("/homework/diary/send", { body: { section_id: Number(section), on: day } }); toast.success(r.queued ? `${r.queued} message(s) queued` : "Already sent to every parent"); refresh(); }
          catch (e) { toast.error(errMsg(e)); throw e; }
        }} />
    </>
  );
}

function HomeworkDialog({ value, onClose, onDone }: { value: Partial<HW>; onClose: () => void; onDone: () => void }) {
  const sections = useSectionOptions();
  const classes = useClasses();
  const subjects = useSubjects();
  const [f, setF] = useState({
    section_id: String(value.section_id ?? ""), subject_id: String(value.subject_id ?? ""), kind: value.kind ?? "homework",
    title: value.title ?? "", details: value.details ?? "", language: value.language ?? "en", assigned_on: value.assigned_on ?? isoToday(),
    due_date: value.due_date ?? "", requires_submission: value.requires_submission ?? false,
  });
  const [files, setFiles] = useState<File[]>([]);
  const [removed, setRemoved] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const secOpt = sections.options.find((o) => String(o.id) === f.section_id);
  const classSubjects = new Set(classes.data?.find((c) => c.id === secOpt?.classId)?.subject_ids ?? []);
  const subjOptions = (subjects.data ?? []).filter((s) => s.is_active && (classSubjects.size === 0 || classSubjects.has(s.id)));
  const isPlan = ["weekly_plan", "monthly_plan", "holiday"].includes(f.kind);
  const tracks = ["homework", "holiday"].includes(f.kind);
  const badDue = !!f.due_date && f.due_date < f.assigned_on;
  const ur = f.language === "ur";
  const save = async () => {
    setBusy(true);
    try {
      const body = { ...f, section_id: Number(f.section_id), subject_id: f.subject_id ? Number(f.subject_id) : null, due_date: f.due_date || null,
        requires_submission: tracks && f.requires_submission };
      const hw = await api<HW>(value.id ? `/homework/${value.id}` : "/homework", { method: value.id ? "PUT" : "POST", body });
      for (const id of removed) await api(`/homework/${hw.id}/attachments/${id}`, { method: "DELETE" });
      for (const file of files) { const fd = new FormData(); fd.append("file", file); await api(`/homework/${hw.id}/attachments`, { form: fd }); }
      toast.success("Saved"); onDone(); onClose();
    } catch (e) { toast.error(errMsg(e)); onDone(); } finally { setBusy(false); }
  };
  const kept = (value.attachments ?? []).filter((a) => !removed.includes(a.id));
  return (
    <Dialog open onOpenChange={onClose} title={value.id ? "Edit" : "Add homework or plan"} size="lg"
      footer={<Button loading={busy} disabled={!f.section_id || f.title.trim().length < 2 || !f.details.trim() || badDue || (isPlan && !f.due_date)} onClick={save}>Save</Button>}>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Class" required><Select value={f.section_id} disabled={!!value.id} onChange={(e) => setF({ ...f, section_id: e.target.value, subject_id: "" })}>
          <option value="">Choose…</option>{sections.options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
        </Select></Field>
        <Field label="Subject" hint="Leave empty for a general note (class teacher)"><Select value={f.subject_id} onChange={(e) => setF({ ...f, subject_id: e.target.value })}>
          <option value="">General</option>{subjOptions.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </Select></Field>
        <Field label="Type"><Select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value, due_date: e.target.value === "weekly_plan" ? addDays(f.assigned_on, 6) : e.target.value === "monthly_plan" ? addDays(f.assigned_on, 29) : f.due_date })}>
          {KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </Select></Field>
        <Field label="Date given" required><Input type="date" value={f.assigned_on} onChange={(e) => setF({ ...f, assigned_on: e.target.value })} /></Field>
        <Field label={isPlan ? "Until" : "Due"} required={isPlan} error={badDue ? "Before the date given" : undefined}><Input type="date" min={f.assigned_on} value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} /></Field>
        <Field label="Language"><Select value={f.language} onChange={(e) => setF({ ...f, language: e.target.value as "en" | "ur" })}><option value="en">English</option><option value="ur">Urdu (right to left)</option></Select></Field>
        <Field label="Title" required className="sm:col-span-3"><Input dir={ur ? "rtl" : undefined} lang={ur ? "ur" : undefined} value={f.title} maxLength={200} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
        <Field label="Details" required className="sm:col-span-3"><Textarea dir={ur ? "rtl" : undefined} lang={ur ? "ur" : undefined} rows={4} value={f.details} maxLength={5000} onChange={(e) => setF({ ...f, details: e.target.value })} /></Field>
      </div>
      {tracks && <label className="mt-3 flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={f.requires_submission} onChange={(e) => setF({ ...f, requires_submission: e.target.checked })} /> Track who submitted it (with feedback)</label>}
      <div className="mt-3">
        <p className="mb-1 text-sm font-medium">Attachments <span className="font-normal text-muted">(PDF, PNG or JPEG, up to 5)</span></p>
        <div className="flex flex-wrap gap-2">
          {kept.map((a) => <span key={a.id} className="flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs"><Paperclip className="size-3" />{a.original_name}<button type="button" aria-label={`Remove ${a.original_name}`} onClick={() => setRemoved([...removed, a.id])}><X className="size-3" /></button></span>)}
          {files.map((file, i) => <span key={i} className="flex items-center gap-1 rounded-md border border-dashed border-primary px-2 py-1 text-xs"><Paperclip className="size-3" />{file.name}<button type="button" aria-label={`Remove ${file.name}`} onClick={() => setFiles(files.filter((_, j) => j !== i))}><X className="size-3" /></button></span>)}
        </div>
        {kept.length + files.length < 5 && <Input type="file" className="mt-2" accept=".pdf,.png,.jpg,.jpeg" onChange={(e) => { const file = e.target.files?.[0]; if (file) setFiles([...files, file]); e.target.value = ""; }} />}
      </div>
    </Dialog>
  );
}

function SubmissionsDialog({ hw, onClose, onDone }: { hw: HW; onClose: () => void; onDone: () => void }) {
  const q = useQuery({ queryKey: ["hw-subs", hw.id], queryFn: () => api<{ rows: { student_id: number; roll_no: number | null; name: string; status: string | null; feedback: string | null }[] }>(`/homework/${hw.id}/submissions`) });
  const [edits, setEdits] = useState<Record<number, { status: string; feedback: string }>>({});
  const [busy, setBusy] = useState(false);
  const rows = q.data?.rows ?? [];
  const val = (r: (typeof rows)[number]) => edits[r.student_id] ?? { status: r.status ?? "", feedback: r.feedback ?? "" };
  const set = (id: number, patch: Partial<{ status: string; feedback: string }>) => {
    const r = rows.find((x) => x.student_id === id)!;
    setEdits({ ...edits, [id]: { ...val(r), ...patch } });
  };
  const allAs = (status: string) => setEdits(Object.fromEntries(rows.map((r) => [r.student_id, { ...val(r), status }])));
  const save = async () => {
    setBusy(true);
    try {
      const body = Object.entries(edits).map(([id, v]) => ({ student_id: Number(id), status: v.status || null, feedback: v.feedback.trim() || null }));
      const r = await api<{ changed: number }>(`/homework/${hw.id}/submissions`, { method: "PUT", body });
      toast.success(`${r.changed} change(s) saved`); onDone(); onClose();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const counts = rows.reduce<Record<string, number>>((a, r) => { const s = val(r).status; if (s) a[s] = (a[s] ?? 0) + 1; return a; }, {});
  return (
    <Dialog open onOpenChange={onClose} title={`Checking: ${hw.title}`} description={`${hw.section} · ${hw.subject ?? "General"} · due ${fmtDate(hw.due_date)}`} size="xl"
      footer={<><span className="mr-auto self-center text-xs text-muted">{STATUSES.filter(([k]) => counts[k]).map(([k, l]) => `${l} ${counts[k]}`).join(" · ") || "Nothing marked yet"}</span>
        <Button loading={busy} disabled={!Object.keys(edits).length} onClick={save}>Save</Button></>}>
      {q.isLoading ? <Skeleton className="h-40" /> : rows.length === 0 ? <Empty title="No students on this class roll" /> : (
        <>
          <div className="mb-2 flex flex-wrap gap-2 text-xs"><span className="self-center text-muted">Mark everyone:</span>{STATUSES.slice(0, 2).map(([k, l]) => <Button key={k} size="sm" variant="outline" onClick={() => allAs(k)}>{l}</Button>)}</div>
          <table className="w-full text-sm">
            <thead><tr className="text-left text-xs text-muted"><th className="w-12 py-1">Roll</th><th>Student</th><th className="w-44">Status</th><th>Feedback</th></tr></thead>
            <tbody>
              {rows.map((r) => {
                const v = val(r);
                return (
                  <tr key={r.student_id} className="border-t border-border">
                    <td className="num py-1.5">{r.roll_no ?? "—"}</td>
                    <td>{r.name}</td>
                    <td><Select value={v.status} onChange={(e) => set(r.student_id, { status: e.target.value })} aria-label={`Status for ${r.name}`}><option value="">Not checked</option>{STATUSES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></td>
                    <td><Input value={v.feedback} maxLength={500} placeholder="Optional" onChange={(e) => set(r.student_id, { feedback: e.target.value })} aria-label={`Feedback for ${r.name}`} /></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </>
      )}
    </Dialog>
  );
}
