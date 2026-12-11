import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BadgeCheck, KeyRound, ShieldAlert } from "lucide-react";
import { useState, type CSSProperties } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Badge, Card, Field, PageHeader, Textarea, useTilt } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export type LicenseStatus = {
  required: boolean;
  state: "missing" | "invalid" | "active" | "expiring" | "grace" | "expired";
  license_id?: string;
  school?: string;
  expires?: string | null;
  days_left?: number | null;
  campuses?: number | null;
  grace_days?: number;
  trial?: boolean;
  trial_days?: number | null;
  message?: string;
};

export const LICENSE_USABLE = new Set(["active", "expiring", "grace"]);
/** An ended license leaves the system read-only: records can be looked at and printed, not changed. */
export const LICENSE_READABLE = new Set([...LICENSE_USABLE, "expired"]);
export const licenseQuery = {
  queryKey: ["license"],
  queryFn: () => fetch("/api/v1/license").then((r) => r.json() as Promise<LicenseStatus>),
  staleTime: 10 * 60_000,
};
export const useLicense = () => useQuery(licenseQuery);

const fmt = (d?: string | null) => (d ? new Date(d + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "Never");

function KeyForm({ onDone, cta }: { onDone?: () => void; cta: string }) {
  const qc = useQueryClient();
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const st = await api<LicenseStatus>("/license", { body: { key } });
      qc.setQueryData(["license"], st);
      toast.success(`Licensed to ${st.school}${st.expires ? `, until ${fmt(st.expires)}` : ""}`);
      setKey("");
      onDone?.();
    } catch (err: any) {
      setError(err.message ?? "The key was not accepted");
    } finally {
      setBusy(false);
    }
  };
  return (
    <form onSubmit={submit} className="space-y-4">
      <Field label="License key">
        <Textarea
          value={key}
          onChange={(e) => setKey(e.target.value)}
          placeholder="SMS1.…"
          rows={4}
          spellCheck={false}
          autoFocus
          className="font-mono text-xs break-all"
          required
        />
      </Field>
      {error && (
        <p role="alert" className="rounded-lg bg-red-500/10 px-3 py-2 text-sm text-danger">
          {error}
        </p>
      )}
      <Button type="submit" className="w-full" size="lg" loading={busy} disabled={key.trim().length < 20}>
        {cta}
      </Button>
    </form>
  );
}

/** Full-screen gate shown before anything else when this copy has no usable license. */
export function ActivateGate({ status }: { status: LicenseStatus }) {
  const tilt = useTilt<HTMLDivElement>();
  const ended = status.state === "expired";
  const trialEnded = ended && status.trial;
  return (
    <div className="grid min-h-full place-items-center p-6">
      <div {...tilt} className="surface-3d tilt animate-pop relative w-full max-w-md space-y-5 p-7 shadow-[var(--edge),var(--shadow-3)]">
        <div className="icon-tile grid size-11 place-items-center rounded-[12px] [&_svg]:relative [&_svg]:z-10" style={{ "--tile": ended ? "#ef4444" : "var(--primary)" } as CSSProperties}>
          {ended ? <ShieldAlert className="size-5" /> : <KeyRound className="size-5" />}
        </div>
        <div>
          <h1 className="text-[28px] font-bold tracking-tight">{trialEnded ? "Trial ended" : ended ? "License ended" : "Activate this copy"}</h1>
          <p className="mt-1 text-sm text-muted">
            {trialEnded
              ? `The ${status.trial_days}-day trial on this computer ended on ${fmt(status.expires)}. Everything entered during the trial is kept: enter a license key from your supplier to continue with it.`
              : ended
              ? `The license for ${status.school} ended on ${fmt(status.expires)}. Your school's data is safe; enter a renewal key from your supplier to continue.`
              : status.state === "invalid"
                ? "The saved license key is not valid. Enter the key you received from your supplier."
                : "Enter the license key you received from your supplier. You only need to do this once."}
          </p>
        </div>
        <KeyForm cta={trialEnded ? "Activate" : ended ? "Renew" : "Activate"} />
      </div>
    </div>
  );
}

/** Settings page: who the copy is licensed to, and replacing the key on renewal. */
export default function LicensePage() {
  const { data } = useLicense();
  const { can } = useAuth();
  const [renewing, setRenewing] = useState(false);
  if (!data) return null;
  const tone = data.state === "active" ? "success" : data.state === "expiring" ? "warning" : "danger";
  return (
    <div className="max-w-2xl">
      <PageHeader title="License" subtitle="Who this copy is licensed to, and until when" />
      <Card className="p-6">
        {!data.required ? (
          <p className="text-sm text-muted">This copy runs without a license check (development build).</p>
        ) : (
          <div className="space-y-5">
            <div className="flex items-start gap-4">
              <div className="icon-tile grid size-12 shrink-0 place-items-center rounded-[13px] [&_svg]:relative [&_svg]:z-10" style={{ "--tile": "#22a55a" } as CSSProperties}>
                <BadgeCheck className="size-6" />
              </div>
              <div className="min-w-0">
                <p className="text-lg font-semibold">{data.trial ? `Trial version (${data.trial_days} days)` : data.school ?? "Not licensed"}</p>
                <p className="text-sm text-muted">License {data.license_id}</p>
              </div>
              <Badge tone={tone} className="ms-auto capitalize">
                {data.trial ? "trial" : data.state === "grace" ? "ended — grace period" : data.state}
              </Badge>
            </div>
            <dl className="grid grid-cols-2 gap-4 text-sm sm:grid-cols-3">
              <div>
                <dt className="text-muted">{data.trial ? "Trial ends" : "Valid until"}</dt>
                <dd className="font-medium">{fmt(data.expires)}</dd>
              </div>
              <div>
                <dt className="text-muted">Days left</dt>
                <dd className="font-medium tabular">{data.days_left == null ? "—" : Math.max(0, data.days_left)}</dd>
              </div>
              <div>
                <dt className="text-muted">Campuses</dt>
                <dd className="font-medium">{data.campuses ?? "Any number"}</dd>
              </div>
            </dl>
            {can("settings.edit") &&
              (renewing ? (
                <KeyForm cta="Save new key" onDone={() => setRenewing(false)} />
              ) : (
                <Button variant="outline" onClick={() => setRenewing(true)}>
                  <KeyRound /> {data.trial ? "Enter a license key" : "Enter a renewal key"}
                </Button>
              ))}
          </div>
        )}
      </Card>
    </div>
  );
}
