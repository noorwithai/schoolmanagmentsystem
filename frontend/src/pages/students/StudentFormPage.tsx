import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle, Field, Input, PageHeader, Select, Textarea } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import { useSectionOptions } from "@/lib/hooks";
import { isoToday } from "@/lib/utils";

type Form = Record<string, string>;
const EMPTY: Form = {
  first_name: "", last_name: "", father_name: "", mother_name: "", b_form_no: "", date_of_birth: "", gender: "male",
  blood_group: "", religion: "Islam", nationality: "Pakistani", address: "", city: "", parent_phone: "", parent_whatsapp: "",
  emergency_contact_name: "", emergency_contact_phone: "", previous_school: "", medical_info: "", fee_category_id: "",
  discount_percent: "0", scholarship_note: "", section_id: "", admission_date: isoToday(), gr_no: "", roll_no: "",
  g_full_name: "", g_relation: "Father", g_cnic: "", g_phone: "", g_whatsapp: "", g_occupation: "", g_consent: "",
};

/** Maps API validation errors ("body.field: message") onto form fields. */
function fieldErrors(e: unknown): Record<string, string> {
  const out: Record<string, string> = {};
  if (e instanceof ApiError && Array.isArray((e.details as any)?.detail)) {
    for (const d of (e.details as any).detail) {
      const loc = (d.loc ?? []).filter((x: string) => x !== "body");
      const key = loc[0] === "guardian" ? `g_${loc[1]}` : loc[0];
      if (key) out[key] = d.msg.replace(/^Value error, /, "");
    }
  }
  return out;
}

export default function StudentFormPage() {
  const { id } = useParams();
  const editing = !!id;
  const nav = useNavigate();
  const qc = useQueryClient();
  const { options } = useSectionOptions();
  const { data: cats } = useQuery({ queryKey: ["fee-categories"], queryFn: () => api<{ id: number; name: string; discount_percent: string }[]>("/fee-categories") });
  const { data: existing } = useQuery({ queryKey: ["student", id], queryFn: () => api<any>(`/students/${id}`), enabled: editing });
  const [f, setF] = useState<Form>(EMPTY);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (existing) {
      const next: Form = { ...EMPTY };
      for (const k of Object.keys(EMPTY)) if (existing[k] != null) next[k] = String(existing[k]);
      setF(next);
    }
  }, [existing]);

  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
    setF((s) => ({ ...s, [k]: e.target.type === "checkbox" ? ((e.target as HTMLInputElement).checked ? "1" : "") : e.target.value }));
  const n = (v: string) => (v.trim() === "" ? null : v.trim());

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrors({});
    setBusy(true);
    const base = {
      first_name: f.first_name.trim(), last_name: n(f.last_name), father_name: f.father_name.trim(), mother_name: n(f.mother_name),
      b_form_no: n(f.b_form_no), date_of_birth: f.date_of_birth, gender: f.gender, blood_group: n(f.blood_group),
      religion: n(f.religion), nationality: f.nationality || "Pakistani", address: n(f.address), city: n(f.city),
      parent_phone: n(f.parent_phone), parent_whatsapp: n(f.parent_whatsapp), emergency_contact_name: n(f.emergency_contact_name),
      emergency_contact_phone: n(f.emergency_contact_phone), previous_school: n(f.previous_school), medical_info: n(f.medical_info),
      fee_category_id: f.fee_category_id ? Number(f.fee_category_id) : null, discount_percent: f.discount_percent || "0",
      scholarship_note: n(f.scholarship_note),
    };
    try {
      if (editing) {
        await api(`/students/${id}`, { method: "PUT", body: { ...base, gr_no: f.gr_no, admission_date: f.admission_date } });
        toast.success("Student updated");
        qc.invalidateQueries({ queryKey: ["student", id] });
        qc.invalidateQueries({ queryKey: ["students"] });
        nav(`/students/${id}`);
      } else {
        const guardian = f.g_full_name
          ? { full_name: f.g_full_name, relation: f.g_relation, cnic: n(f.g_cnic), phone: f.g_phone, whatsapp: n(f.g_whatsapp), occupation: n(f.g_occupation), whatsapp_consent: !!f.g_consent }
          : null;
        const r = await api<{ id: number; admission_no: string }>("/students", {
          body: { ...base, section_id: Number(f.section_id), admission_date: f.admission_date, gr_no: n(f.gr_no), roll_no: f.roll_no ? Number(f.roll_no) : null, guardian },
        });
        toast.success(`Admitted — admission no. ${r.admission_no}`);
        qc.invalidateQueries({ queryKey: ["students"] });
        qc.invalidateQueries({ queryKey: ["dashboard"] });
        nav(`/students/${r.id}`);
      }
    } catch (err) {
      const fe = fieldErrors(err);
      setErrors(fe);
      toast.error(Object.keys(fe).length ? "Please correct the highlighted fields" : (err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const inp = (k: string, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <Input value={f[k]} onChange={set(k)} aria-invalid={!!errors[k]} {...props} />
  );

  return (
    <form onSubmit={submit}>
      <PageHeader
        title={editing ? `Edit ${existing?.full_name ?? "student"}` : "New admission"}
        subtitle={editing ? existing?.admission_no : "Admission and GR numbers are generated automatically"}
        actions={<>
          <Button type="button" variant="outline" onClick={() => nav(-1)}>Cancel</Button>
          <Button type="submit" loading={busy}>{editing ? "Save changes" : "Admit student"}</Button>
        </>}
      />
      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader><CardTitle>Student information</CardTitle></CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <Field label="First name" required error={errors.first_name}>{inp("first_name", { required: true, autoFocus: !editing })}</Field>
            <Field label="Last name" error={errors.last_name}>{inp("last_name")}</Field>
            <Field label="Gender" required error={errors.gender}>
              <Select value={f.gender} onChange={set("gender")}><option value="male">Male</option><option value="female">Female</option><option value="other">Other</option></Select>
            </Field>
            <Field label="Father's name" required error={errors.father_name}>{inp("father_name", { required: true })}</Field>
            <Field label="Mother's name" error={errors.mother_name}>{inp("mother_name")}</Field>
            <Field label="Date of birth" required error={errors.date_of_birth}>{inp("date_of_birth", { type: "date", required: true, max: isoToday() })}</Field>
            <Field label="B-Form number" hint="00000-0000000-0" error={errors.b_form_no}>{inp("b_form_no", { placeholder: "35202-1234567-1" })}</Field>
            <Field label="Blood group" error={errors.blood_group}>
              <Select value={f.blood_group} onChange={set("blood_group")}>
                <option value="">Unknown</option>{["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"].map((b) => <option key={b}>{b}</option>)}
              </Select>
            </Field>
            <Field label="Religion">{inp("religion")}</Field>
            <Field label="Address" className="sm:col-span-2" error={errors.address}>{inp("address")}</Field>
            <Field label="City">{inp("city")}</Field>
            <Field label="Parent mobile" error={errors.parent_phone}>{inp("parent_phone", { placeholder: "0300-1234567", inputMode: "tel" })}</Field>
            <Field label="Parent WhatsApp" error={errors.parent_whatsapp}>{inp("parent_whatsapp", { inputMode: "tel" })}</Field>
            <Field label="Previous school">{inp("previous_school")}</Field>
            <Field label="Emergency contact">{inp("emergency_contact_name")}</Field>
            <Field label="Emergency phone" error={errors.emergency_contact_phone}>{inp("emergency_contact_phone", { inputMode: "tel" })}</Field>
            <Field label="Medical information" className="sm:col-span-2 lg:col-span-3">
              <Textarea value={f.medical_info} onChange={set("medical_info")} placeholder="Allergies, conditions, medication…" />
            </Field>
          </CardContent>
        </Card>
        <div className="space-y-4">
          <Card>
            <CardHeader><CardTitle>Admission</CardTitle></CardHeader>
            <CardContent className="grid gap-4">
              {!editing && (
                <Field label="Class & section" required error={errors.section_id}>
                  <Select value={f.section_id} onChange={set("section_id")} required>
                    <option value="">Select…</option>
                    {options.map((o) => <option key={o.id} value={o.id}>{o.label} ({o.section.student_count}/{o.section.capacity})</option>)}
                  </Select>
                </Field>
              )}
              <Field label="Admission date" required>{inp("admission_date", { type: "date", required: true, max: isoToday() })}</Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label="GR number" hint={editing ? undefined : "Auto if blank"} error={errors.gr_no}>{inp("gr_no", { required: editing })}</Field>
                {!editing && <Field label="Roll no." hint="Auto if blank" error={errors.roll_no}>{inp("roll_no", { type: "number", min: 1 })}</Field>}
              </div>
              <Field label="Fee category">
                <Select value={f.fee_category_id} onChange={set("fee_category_id")}>
                  <option value="">Regular</option>
                  {cats?.map((c) => <option key={c.id} value={c.id}>{c.name} ({Number(c.discount_percent)}% off)</option>)}
                </Select>
              </Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label="Discount %" error={errors.discount_percent}>{inp("discount_percent", { type: "number", min: 0, max: 100, step: "0.01" })}</Field>
                <Field label="Scholarship note">{inp("scholarship_note")}</Field>
              </div>
            </CardContent>
          </Card>
          {!editing && (
            <Card>
              <CardHeader><CardTitle>Guardian</CardTitle></CardHeader>
              <CardContent className="grid gap-4">
                <p className="text-xs text-muted">If the CNIC (or name + phone) matches an existing guardian, the student is linked as a sibling.</p>
                <div className="grid grid-cols-2 gap-3">
                  <Field label="Full name" error={errors.g_full_name}>{inp("g_full_name")}</Field>
                  <Field label="Relation">
                    <Select value={f.g_relation} onChange={set("g_relation")}>{["Father", "Mother", "Guardian", "Uncle", "Grandfather", "Brother"].map((r) => <option key={r}>{r}</option>)}</Select>
                  </Field>
                </div>
                <Field label="CNIC" error={errors.g_cnic}>{inp("g_cnic", { placeholder: "35202-1234567-1" })}</Field>
                <div className="grid grid-cols-2 gap-3">
                  <Field label="Mobile" required={!!f.g_full_name} error={errors.g_phone}>{inp("g_phone", { required: !!f.g_full_name, inputMode: "tel" })}</Field>
                  <Field label="WhatsApp" error={errors.g_whatsapp}>{inp("g_whatsapp", { inputMode: "tel" })}</Field>
                </div>
                <Field label="Occupation">{inp("g_occupation")}</Field>
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={!!f.g_consent} onChange={set("g_consent")} />
                  Guardian consents to WhatsApp messages
                </label>
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </form>
  );
}
