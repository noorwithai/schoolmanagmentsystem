import * as Tabs from "@radix-ui/react-tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ImageUp, Plus, Save } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, CardHeader, CardTitle, Field, Input, PageHeader, Select, Skeleton } from "@/components/ui/primitives";
import { api, fetchBlobUrl } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg, useSessions } from "@/lib/hooks";
import { cn, fmtDate, titleCase } from "@/lib/utils";

const tabCls = "border-b-2 border-transparent px-3 py-2 text-sm text-muted data-[state=active]:border-primary data-[state=active]:font-medium data-[state=active]:text-primary";
const ACCENTS = [["teal", "#0f766e"], ["indigo", "#4f46e5"], ["blue", "#2563eb"], ["emerald", "#059669"], ["rose", "#e11d48"], ["amber", "#b45309"]];

export default function SettingsPage() {
  const { can } = useAuth();
  return (
    <>
      <PageHeader title="Settings" subtitle="School profile, branding, sessions, fee heads and campuses" />
      <Tabs.Root defaultValue="school">
        <Tabs.List className="mb-4 flex gap-1 overflow-x-auto border-b border-border">
          <Tabs.Trigger value="school" className={tabCls}>School profile</Tabs.Trigger>
          <Tabs.Trigger value="sessions" className={tabCls}>Academic sessions</Tabs.Trigger>
          {can("fees.view") && <Tabs.Trigger value="fees" className={tabCls}>Fee heads</Tabs.Trigger>}
          {can("campuses.view") && <Tabs.Trigger value="campuses" className={tabCls}>Campuses</Tabs.Trigger>}
        </Tabs.List>
        <Tabs.Content value="school"><Profile editable={can("settings.edit")} /></Tabs.Content>
        <Tabs.Content value="sessions"><Sessions /></Tabs.Content>
        <Tabs.Content value="fees"><FeeHeads /></Tabs.Content>
        <Tabs.Content value="campuses"><Campuses /></Tabs.Content>
      </Tabs.Root>
    </>
  );
}

function Profile({ editable }: { editable: boolean }) {
  const { reload } = useAuth();
  const { data } = useQuery({ queryKey: ["profile"], queryFn: () => api<any>("/settings/profile") });
  const [f, setF] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [logo, setLogo] = useState<string | null>(null);
  useEffect(() => { if (data) setF(data); }, [data]);
  useEffect(() => { if (data?.logo_path) fetchBlobUrl("/settings/files/logo").then(setLogo); }, [data?.logo_path]);
  if (!f) return <Skeleton className="h-96" />;
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.type === "number" ? Number(e.target.value) : e.target.value });
  const save = async () => {
    setBusy(true);
    const keys = ["school_name", "school_name_ur", "tagline", "principal_name", "address", "phone", "email", "website", "currency", "date_format", "school_start_time", "school_end_time", "financial_year_start_month", "default_language", "theme_color", "late_fee_per_day", "fee_due_day", "sibling_discount_percent"];
    const body = Object.fromEntries(keys.map((k) => [k, f[k] === "" ? null : f[k]]));
    try { await api("/settings/profile", { method: "PUT", body }); toast.success("Settings saved"); document.documentElement.dataset.accent = f.theme_color; localStorage.setItem("sms.accent", f.theme_color); await reload(); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const upload = async (kind: string, file: File) => {
    const fd = new FormData(); fd.append("file", file);
    try { await api(`/settings/files/${kind}`, { form: fd }); toast.success(`${titleCase(kind)} uploaded`); if (kind === "logo") setLogo(await fetchBlobUrl("/settings/files/logo")); }
    catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div className="grid gap-4 xl:grid-cols-3">
      <Card className="xl:col-span-2">
        <CardHeader><CardTitle>School details</CardTitle>{editable && <Button onClick={save} loading={busy}><Save /> Save</Button>}</CardHeader>
        <CardContent className="grid gap-4 sm:grid-cols-2">
          <Field label="School name" required><Input value={f.school_name} onChange={set("school_name")} disabled={!editable} /></Field>
          <Field label="School name (Urdu)"><Input dir="rtl" value={f.school_name_ur ?? ""} onChange={set("school_name_ur")} disabled={!editable} /></Field>
          <Field label="Tagline / motto"><Input value={f.tagline ?? ""} onChange={set("tagline")} disabled={!editable} /></Field>
          <Field label="Principal"><Input value={f.principal_name ?? ""} onChange={set("principal_name")} disabled={!editable} /></Field>
          <Field label="Address" className="sm:col-span-2"><Input value={f.address ?? ""} onChange={set("address")} disabled={!editable} /></Field>
          <Field label="Phone"><Input value={f.phone ?? ""} onChange={set("phone")} disabled={!editable} /></Field>
          <Field label="Email"><Input value={f.email ?? ""} onChange={set("email")} disabled={!editable} /></Field>
          <Field label="School opens"><Input type="time" value={f.school_start_time} onChange={set("school_start_time")} disabled={!editable} /></Field>
          <Field label="School closes"><Input type="time" value={f.school_end_time} onChange={set("school_end_time")} disabled={!editable} /></Field>
          <Field label="Currency"><Input value={f.currency} onChange={set("currency")} disabled={!editable} /></Field>
          <Field label="Date format"><Select value={f.date_format} onChange={set("date_format")} disabled={!editable}>{["DD-MM-YYYY", "DD/MM/YYYY", "YYYY-MM-DD", "MM/DD/YYYY"].map((d) => <option key={d}>{d}</option>)}</Select></Field>
          <Field label="Financial year starts (month)"><Input type="number" min={1} max={12} value={f.financial_year_start_month} onChange={set("financial_year_start_month")} disabled={!editable} /></Field>
          <Field label="Default language"><Select value={f.default_language} onChange={set("default_language")} disabled={!editable}><option value="en">English</option><option value="ur">اردو</option></Select></Field>
          <Field label="Fee due day of month"><Input type="number" min={1} max={28} value={f.fee_due_day} onChange={set("fee_due_day")} disabled={!editable} /></Field>
          <Field label="Late fee per day" hint="0 disables late fines"><Input type="number" min={0} value={f.late_fee_per_day} onChange={set("late_fee_per_day")} disabled={!editable} /></Field>
          <Field label="Sibling discount %" hint="Applied to younger siblings"><Input type="number" min={0} max={100} value={f.sibling_discount_percent} onChange={set("sibling_discount_percent")} disabled={!editable} /></Field>
        </CardContent>
      </Card>
      <div className="space-y-4">
        <Card>
          <CardHeader><CardTitle>Branding</CardTitle></CardHeader>
          <CardContent className="space-y-4">
            <div className="flex items-center gap-4">
              <div className="grid size-20 place-items-center overflow-hidden rounded-xl border border-border bg-surface-2">
                {logo ? <img src={logo} alt="School logo" className="size-full object-contain" /> : <ImageUp className="size-6 text-muted" />}
              </div>
              <p className="text-xs text-muted">Logo appears on vouchers, receipts, registers and certificates. PNG or JPEG, max 5 MB.</p>
            </div>
            {editable && (["logo", "stamp", "signature"] as const).map((k) => (
              <Field key={k} label={k === "signature" ? "Principal signature" : `School ${k}`}>
                <Input type="file" accept="image/png,image/jpeg" onChange={(e) => e.target.files?.[0] && upload(k, e.target.files[0])} />
              </Field>
            ))}
            <Field label="Theme colour">
              <div className="flex gap-2">
                {ACCENTS.map(([name, hex]) => (
                  <button key={name} type="button" disabled={!editable} onClick={() => { setF({ ...f, theme_color: name }); document.documentElement.dataset.accent = name; }}
                    className={cn("size-8 rounded-full ring-offset-2 ring-offset-[var(--surface)]", f.theme_color === name && "ring-2 ring-[var(--text)]")} style={{ background: hex }} aria-label={name} />
                ))}
              </div>
            </Field>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

function Sessions() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const { data } = useSessions();
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ name: "", start_date: "", end_date: "", is_current: false });
  const [busy, setBusy] = useState(false);
  const makeCurrent = async (s: any) => {
    try { await api(`/sessions/${s.id}`, { method: "PUT", body: { ...s, is_current: true } }); toast.success(`${s.name} is now the current session`); qc.invalidateQueries(); }
    catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <Card>
      <CardHeader><CardTitle>Academic sessions</CardTitle>{can("sessions.create") && <Button size="sm" onClick={() => setOpen(true)}><Plus /> New session</Button>}</CardHeader>
      <CardContent>
        <ul className="divide-y divide-border">
          {data?.map((s) => (
            <li key={s.id} className="flex items-center justify-between py-2.5 text-sm">
              <div><p className="font-medium">{s.name} {s.is_current && <Badge tone="success">Current</Badge>}</p><p className="num text-xs text-muted">{fmtDate(s.start_date)} → {fmtDate(s.end_date)}</p></div>
              {!s.is_current && can("sessions.edit") && <Button size="sm" variant="outline" onClick={() => makeCurrent(s)}>Make current</Button>}
            </li>
          ))}
        </ul>
      </CardContent>
      <Dialog open={open} onOpenChange={setOpen} title="New academic session" size="sm"
        footer={<Button loading={busy} disabled={!f.name || !f.start_date || !f.end_date} onClick={async () => {
          setBusy(true);
          try { await api("/sessions", { body: f }); toast.success("Session created"); qc.invalidateQueries({ queryKey: ["sessions"] }); setOpen(false); }
          catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
        }}>Create</Button>}>
        <div className="grid gap-3">
          <Field label="Name" required><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="2027-2028" /></Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Starts" required><Input type="date" value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value })} /></Field>
            <Field label="Ends" required><Input type="date" value={f.end_date} onChange={(e) => setF({ ...f, end_date: e.target.value })} /></Field>
          </div>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={f.is_current} onChange={(e) => setF({ ...f, is_current: e.target.checked })} /> Make this the current session now</label>
        </div>
      </Dialog>
    </Card>
  );
}

function FeeHeads() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["fee-heads"], queryFn: () => api<any[]>("/fees/heads") });
  const [edit, setEdit] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  return (
    <Card>
      <CardHeader><CardTitle>Fee heads</CardTitle>{can("fees.create") && <Button size="sm" onClick={() => setEdit({ name: "", code: "", frequency: "monthly", discount_applicable: true, is_active: true })}><Plus /> New fee head</Button>}</CardHeader>
      <CardContent>
        <ul className="divide-y divide-border">
          {data?.map((h) => (
            <li key={h.id} className="flex items-center justify-between py-2.5 text-sm">
              <div><p className="font-medium">{h.name} <span className="num text-xs text-muted">{h.code}</span></p><p className="text-xs text-muted">{titleCase(h.frequency)} · {h.discount_applicable ? "discount applies" : "no discount"}</p></div>
              <div className="flex items-center gap-2">{!h.is_active && <Badge>Inactive</Badge>}{can("fees.edit") && <Button size="sm" variant="outline" onClick={() => setEdit(h)}>Edit</Button>}</div>
            </li>
          ))}
        </ul>
      </CardContent>
      {edit && (
        <Dialog open onOpenChange={() => setEdit(null)} title={edit.id ? "Edit fee head" : "New fee head"} size="sm"
          footer={<Button loading={busy} disabled={!edit.name || !edit.code} onClick={async () => {
            setBusy(true);
            try { await api(edit.id ? `/fees/heads/${edit.id}` : "/fees/heads", { method: edit.id ? "PUT" : "POST", body: { name: edit.name, name_ur: edit.name_ur || null, code: edit.code, frequency: edit.frequency, discount_applicable: edit.discount_applicable, is_active: edit.is_active } }); toast.success("Saved"); qc.invalidateQueries({ queryKey: ["fee-heads"] }); setEdit(null); }
            catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
          }}>Save</Button>}>
          <div className="grid gap-3">
            <Field label="Name" required><Input value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></Field>
            <Field label="Code" required><Input value={edit.code} onChange={(e) => setEdit({ ...edit, code: e.target.value.toUpperCase() })} /></Field>
            <Field label="Frequency"><Select value={edit.frequency} onChange={(e) => setEdit({ ...edit, frequency: e.target.value })}>{["monthly", "one_time", "annual", "exam", "custom"].map((x) => <option key={x} value={x}>{titleCase(x)}</option>)}</Select></Field>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={edit.discount_applicable} onChange={(e) => setEdit({ ...edit, discount_applicable: e.target.checked })} /> Discounts & scholarships apply</label>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={edit.is_active} onChange={(e) => setEdit({ ...edit, is_active: e.target.checked })} /> Active</label>
          </div>
        </Dialog>
      )}
    </Card>
  );
}

function Campuses() {
  const { can, reload } = useAuth();
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["campuses"], queryFn: () => api<any[]>("/campuses") });
  const [f, setF] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  return (
    <Card>
      <CardHeader><CardTitle>Campuses</CardTitle>{can("campuses.create") && <Button size="sm" onClick={() => setF({ name: "", code: "", address: "", phone: "", is_active: true })}><Plus /> New campus</Button>}</CardHeader>
      <CardContent>
        <p className="mb-3 text-xs text-muted">Each campus has fully separate students, staff, fees and attendance. Organisation-level users switch campus from the top bar.</p>
        <ul className="divide-y divide-border">
          {data?.map((c) => (
            <li key={c.id} className="flex items-center justify-between py-2.5 text-sm">
              <div><p className="font-medium">{c.name} <span className="num text-xs text-muted">{c.code}</span></p><p className="text-xs text-muted">{c.address}</p></div>
              <div className="flex items-center gap-2">{!c.is_active && <Badge>Inactive</Badge>}{can("campuses.edit") && <Button size="sm" variant="outline" onClick={() => setF(c)}>Edit</Button>}</div>
            </li>
          ))}
        </ul>
      </CardContent>
      {f && (
        <Dialog open onOpenChange={() => setF(null)} title={f.id ? "Edit campus" : "New campus"} size="sm"
          footer={<Button loading={busy} disabled={!f.name || !f.code} onClick={async () => {
            setBusy(true);
            try { await api(f.id ? `/campuses/${f.id}` : "/campuses", { method: f.id ? "PUT" : "POST", body: { name: f.name, code: f.code, address: f.address || null, phone: f.phone || null, email: f.email || null, is_active: f.is_active } }); toast.success("Saved"); qc.invalidateQueries({ queryKey: ["campuses"] }); await reload(); setF(null); }
            catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
          }}>Save</Button>}>
          <div className="grid gap-3">
            <Field label="Name" required><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
            <Field label="Code" required><Input value={f.code} onChange={(e) => setF({ ...f, code: e.target.value.toUpperCase() })} /></Field>
            <Field label="Address"><Input value={f.address ?? ""} onChange={(e) => setF({ ...f, address: e.target.value })} /></Field>
            <Field label="Phone"><Input value={f.phone ?? ""} onChange={(e) => setF({ ...f, phone: e.target.value })} /></Field>
          </div>
        </Dialog>
      )}
    </Card>
  );
}
