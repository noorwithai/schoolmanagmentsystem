import { useQueryClient } from "@tanstack/react-query";
import { ArchiveRestore, CheckCircle2, School } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, Field, Input } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useLicense } from "./LicensePage";

/** First-time setup wizard: school profile, academic session, administrator account. */
export default function SetupPage() {
  const qc = useQueryClient();
  const year = new Date().getMonth() >= 3 ? new Date().getFullYear() : new Date().getFullYear() - 1;
  const [step, setStep] = useState(0);
  const [busy, setBusy] = useState(false);
  const lic = useLicense().data;
  const licensed = lic?.trial ? undefined : lic?.school; // installed copies: start from the name on the license
  const [f, setF] = useState({
    school_name: licensed ?? "",
    campus_name: "Main Campus",
    campus_code: "MAIN",
    address: "",
    phone: "",
    session_name: `${year}-${year + 1}`,
    session_start: `${year}-04-01`,
    session_end: `${year + 1}-03-31`,
    create_default_classes: true,
    admin_full_name: "",
    admin_username: "admin",
    admin_password: "",
    confirm: "",
  });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setF((s) => ({ ...s, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value }));
  const pwOk = f.admin_password.length >= 8 && /\d/.test(f.admin_password) && /[a-z]/.test(f.admin_password) && /[A-Z]/.test(f.admin_password);

  const submit = async () => {
    if (f.admin_password !== f.confirm) return toast.error("Passwords do not match");
    setBusy(true);
    try {
      const { confirm: _c, ...body } = f;
      await api("/system/setup", { body: { ...body, address: f.address || null, phone: f.phone || null } });
      toast.success("Setup complete. Please sign in.");
      await qc.invalidateQueries({ queryKey: ["setup-status"] });
    } catch (e: any) {
      toast.error(e.message);
    } finally {
      setBusy(false);
    }
  };
  const steps = ["School", "Academic session", "Administrator"];

  // Moving to a new computer: bring back a backup from the old one instead of starting empty.
  const fileRef = useRef<HTMLInputElement>(null);
  const [restoring, setRestoring] = useState(false);
  const restore = async (file: File) => {
    if (!window.confirm(`Restore the school's data from ${file.name}? Sign in afterwards with the usernames and passwords from the old computer.`)) return;
    setRestoring(true);
    const form = new FormData();
    form.append("file", file);
    try {
      await api("/system/restore", { form });
      toast.success("Data restored. Sign in with your usual username and password.");
      await qc.invalidateQueries({ queryKey: ["setup-status"] });
    } catch (e: any) {
      toast.error(e.message);
    } finally {
      setRestoring(false);
    }
  };

  return (
    <div className="grid min-h-full place-items-center p-6">
      <Card className="w-full max-w-xl p-6">
        <div className="mb-6 flex items-center gap-3">
          <div className="grid size-11 place-items-center rounded-xl bg-primary-soft text-primary">
            <School className="size-5" />
          </div>
          <div>
            <h1 className="text-lg font-semibold">Welcome — let's set up your school</h1>
            <p className="text-sm text-muted">This runs once. Everything can be changed later in Settings.</p>
          </div>
        </div>
        <ol className="mb-6 flex gap-2">
          {steps.map((s, i) => (
            <li key={s} className={`flex flex-1 items-center gap-2 rounded-lg border px-3 py-2 text-xs ${i === step ? "border-primary bg-primary-soft text-primary" : "border-border text-muted"}`}>
              {i < step ? <CheckCircle2 className="size-4" /> : <span className="num font-semibold">{i + 1}</span>} {s}
            </li>
          ))}
        </ol>
        {step === 0 && (
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="School name" required className="sm:col-span-2"><Input value={f.school_name} onChange={set("school_name")} /></Field>
            <Field label="Campus name" required><Input value={f.campus_name} onChange={set("campus_name")} /></Field>
            <Field label="Campus code" required hint="Short code, e.g. MAIN"><Input value={f.campus_code} onChange={set("campus_code")} /></Field>
            <Field label="Address" className="sm:col-span-2"><Input value={f.address} onChange={set("address")} /></Field>
            <Field label="Phone"><Input value={f.phone} onChange={set("phone")} /></Field>
          </div>
        )}
        {step === 1 && (
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Session name" required className="sm:col-span-2"><Input value={f.session_name} onChange={set("session_name")} /></Field>
            <Field label="Starts" required><Input type="date" value={f.session_start} onChange={set("session_start")} /></Field>
            <Field label="Ends" required><Input type="date" value={f.session_end} onChange={set("session_end")} /></Field>
            <label className="flex items-center gap-2 text-sm sm:col-span-2">
              <input type="checkbox" checked={f.create_default_classes} onChange={set("create_default_classes")} className="size-4 accent-[var(--primary)]" />
              Create Playgroup, Nursery, Prep and Class 1–10 (section A each)
            </label>
          </div>
        )}
        {step === 2 && (
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Your full name" required className="sm:col-span-2"><Input value={f.admin_full_name} onChange={set("admin_full_name")} /></Field>
            <Field label="Username" required><Input value={f.admin_username} onChange={set("admin_username")} autoComplete="username" /></Field>
            <div />
            <Field label="Password" required hint="8+ characters with upper & lower case and a digit" error={f.admin_password && !pwOk ? "Password is too weak" : undefined}>
              <Input type="password" value={f.admin_password} onChange={set("admin_password")} autoComplete="new-password" />
            </Field>
            <Field label="Confirm password" required error={f.confirm && f.confirm !== f.admin_password ? "Does not match" : undefined}>
              <Input type="password" value={f.confirm} onChange={set("confirm")} autoComplete="new-password" />
            </Field>
          </div>
        )}
        <div className="mt-6 flex justify-between">
          <Button variant="outline" disabled={step === 0} onClick={() => setStep((s) => s - 1)}>Back</Button>
          {step < 2 ? (
            <Button onClick={() => setStep((s) => s + 1)} disabled={step === 0 ? !f.school_name || !f.campus_code : !f.session_name}>Continue</Button>
          ) : (
            <Button onClick={submit} loading={busy} disabled={!pwOk || f.admin_password !== f.confirm || f.admin_full_name.length < 2}>Finish setup</Button>
          )}
        </div>
        <div className="mt-6 flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-[var(--hairline)] pt-4 text-sm text-muted">
          <span>Moving from another computer?</span>
          <input ref={fileRef} type="file" accept=".zip" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) restore(f); }} />
          <Button variant="outline" size="sm" loading={restoring} onClick={() => fileRef.current?.click()}>
            <ArchiveRestore /> Restore from a backup file
          </Button>
        </div>
      </Card>
    </div>
  );
}
