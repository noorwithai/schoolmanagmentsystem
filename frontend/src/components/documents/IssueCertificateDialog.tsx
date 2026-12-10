import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FileBadge, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Select } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";
import { cn } from "@/lib/utils";

export type CertType = "slc" | "character" | "bonafide" | "experience";
export const CERT_LABEL: Record<string, string> = {
  slc: "School leaving certificate", character: "Character certificate", bonafide: "Bonafide certificate",
  experience: "Experience certificate", student_id_card: "Student ID card", employee_id_card: "Employee ID card",
};
type Person = { id: number; name: string; detail: string };

/** Search box for a student or an employee. */
export function PersonPicker({ kind, value, onChange }: { kind: "student" | "employee"; value: Person | null; onChange: (p: Person | null) => void }) {
  const [q, setQ] = useState("");
  const [deb, setDeb] = useState("");
  useEffect(() => { const t = setTimeout(() => setDeb(q.trim()), 250); return () => clearTimeout(t); }, [q]);
  const res = useQuery({
    queryKey: ["person-pick", kind, deb], enabled: deb.length >= 2,
    queryFn: async (): Promise<Person[]> => kind === "student"
      ? (await api<{ items: any[] }>(`/students?q=${encodeURIComponent(deb)}&page_size=8&status=all`)).items.map((s) => ({ id: s.id, name: s.full_name, detail: `${s.admission_no} · ${s.class_name ? `${s.class_name} ${s.section_name ?? ""}` : s.status}` }))
      : (await api<{ items: any[] }>(`/employees?q=${encodeURIComponent(deb)}&page_size=8&status=all`)).items.map((e) => ({ id: e.id, name: e.full_name, detail: `${e.employee_no} · ${e.designation}` })),
  });
  if (value) return (
    <div className="flex items-center gap-2 rounded-md border border-border px-3 py-2 text-sm">
      <div className="flex-1"><p className="font-medium">{value.name}</p><p className="text-xs text-muted">{value.detail}</p></div>
      <Button size="sm" variant="ghost" onClick={() => onChange(null)}>Change</Button>
    </div>
  );
  return (
    <div className="relative">
      <Search className="pointer-events-none absolute start-2.5 top-2.5 size-4 text-muted" />
      <Input className="ps-8" autoFocus placeholder={kind === "student" ? "Name or admission number" : "Name or employee number"} value={q} onChange={(e) => setQ(e.target.value)} />
      {deb.length >= 2 && (
        <ul className="mt-1 max-h-56 overflow-auto rounded-md border border-border">
          {res.data?.map((p) => (
            <li key={p.id}><button type="button" className="w-full px-3 py-1.5 text-start text-sm hover:bg-surface-2" onClick={() => onChange(p)}>
              <span className="font-medium">{p.name}</span> <span className="text-xs text-muted">{p.detail}</span></button></li>
          ))}
          {res.data?.length === 0 && <li className="px-3 py-2 text-sm text-muted">No match</li>}
        </ul>
      )}
    </div>
  );
}

export function IssueCertificateDialog({ initialType = "bonafide", person: initialPerson = null, onClose }:
  { initialType?: CertType; person?: Person | null; onClose: () => void }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const [type, setType] = useState<CertType>(initialType);
  const [person, setPerson] = useState<Person | null>(initialPerson);
  const [conduct, setConduct] = useState("good");
  const [purpose, setPurpose] = useState("");
  const [allowDues, setAllowDues] = useState(false);
  const [busy, setBusy] = useState(false);
  const kind = type === "experience" ? "employee" : "student";
  useEffect(() => { if (!initialPerson) setPerson(null); }, [kind, initialPerson]);
  const body = { doc_type: type, conduct, purpose: purpose || null, allow_outstanding: allowDues,
    ...(kind === "student" ? { student_id: person?.id } : { employee_id: person?.id }) };
  const preview = useQuery({
    queryKey: ["cert-preview", type, person?.id, conduct, purpose], enabled: !!person, retry: false,
    queryFn: () => api<{ title: string; body: string; outstanding: string | null }>("/documents/certificates/preview", { body }),
  });
  const dues = Number(preview.data?.outstanding ?? 0);
  const types: CertType[] = can("employees.view") ? ["bonafide", "character", "slc", "experience"] : ["bonafide", "character", "slc"];
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="xl" title="Issue a certificate"
      description="Each certificate gets a serial number and a QR code that anyone can scan to check it is genuine. The wording comes from the template and is frozen when issued."
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!person || !preview.data || (type === "slc" && dues > 0 && !allowDues)} onClick={async () => {
        setBusy(true);
        try {
          const d = await api<any>("/documents/certificates", { body });
          toast.success(`${CERT_LABEL[type]} ${d.serial_no} issued`);
          // printing counts the print, so refresh the register only after the PDF is fetched
          await openFile(`/documents/issued/${d.id}/pdf`).catch((e) => toast.error(errMsg(e)));
          qc.invalidateQueries({ queryKey: ["issued-docs"] });
          onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}><FileBadge /> Issue & print</Button></>}>
      <div className="grid gap-4 md:grid-cols-[18rem_1fr]">
        <div className="space-y-3">
          <Field label="Certificate">
            <Select value={type} onChange={(e) => setType(e.target.value as CertType)}>{types.map((t) => <option key={t} value={t}>{CERT_LABEL[t]}</option>)}</Select>
          </Field>
          <Field label={kind === "student" ? "Student" : "Employee"} required><PersonPicker kind={kind} value={person} onChange={setPerson} /></Field>
          {type !== "bonafide" && <Field label="Conduct"><Select value={conduct} onChange={(e) => setConduct(e.target.value)}>
            {["excellent", "very good", "good", "satisfactory"].map((c) => <option key={c} value={c}>{c[0].toUpperCase() + c.slice(1)}</option>)}</Select></Field>}
          {(type === "bonafide" || type === "experience") && <Field label="Purpose" hint="e.g. passport application, bank account"><Input maxLength={120} value={purpose} onChange={(e) => setPurpose(e.target.value)} /></Field>}
          {type === "slc" && dues > 0 && (
            <div className="rounded-md border border-amber-500/30 bg-amber-500/10 p-2.5 text-sm">
              Outstanding fees: <b className="num">{preview.data?.outstanding}</b>.
              {can("fees.approve") ? <label className="mt-1.5 flex items-center gap-2"><input type="checkbox" checked={allowDues} onChange={(e) => setAllowDues(e.target.checked)} /> Issue anyway (recorded in the audit log)</label>
                : <span className="block text-muted">Clear the dues first, or ask someone who can approve fees.</span>}
            </div>
          )}
        </div>
        <div className={cn("min-h-64 rounded-md border border-border bg-surface-2 p-5", !person && "flex items-center justify-center")}>
          {!person ? <p className="text-sm text-muted">Choose a {kind} to see the wording.</p>
            : preview.isLoading ? <p className="text-sm text-muted">Preparing…</p>
            : preview.error ? <p className="text-sm text-danger">{errMsg(preview.error)}</p>
            : preview.data && <>
              <p className="mb-3 text-center text-lg font-semibold text-primary">{preview.data.title}</p>
              {preview.data.body.split("\n\n").map((p, i) => <p key={i} className="mb-3 text-sm leading-relaxed">{p}</p>)}
            </>}
        </div>
      </div>
    </Dialog>
  );
}
