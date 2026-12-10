import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, DatabaseBackup, Download, HardDriveUpload, RotateCcw, Save, ShieldCheck, Trash2, Upload } from "lucide-react";
import { useEffect, useRef, useState, type CSSProperties } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Badge, Card, Field, Input, PageHeader } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";

type Item = { name: string; kind: string; created: string; size: number; version?: string; school?: string; copied: boolean };
type Overview = {
  supported: boolean;
  folder: string | null;
  settings: { enabled: boolean; time: string; keep: number; copy_to?: string };
  last_backup: string | null;
  last_copy: { at: string; ok: boolean; error?: string; folder?: string } | null;
  warnings: string[];
  items: Item[];
};

const KIND: Record<string, { label: string; tone: "primary" | "success" | "warning" | "info" | "neutral" }> = {
  daily: { label: "Daily", tone: "success" },
  manual: { label: "Manual", tone: "primary" },
  imported: { label: "Uploaded", tone: "info" },
  "before-upgrade": { label: "Before update", tone: "neutral" },
  "before-restore": { label: "Before restore", tone: "warning" },
};

const when = (iso: string) => new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
const size = (b: number) => (b >= 1024 ** 3 ? `${(b / 1024 ** 3).toFixed(1)} GB` : b >= 1024 ** 2 ? `${(b / 1024 ** 2).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`);
function ago(iso: string) {
  const h = (Date.now() - new Date(iso).getTime()) / 36e5;
  if (h < 1) return "less than an hour ago";
  if (h < 24) return `${Math.floor(h)} hour${h < 2 ? "" : "s"} ago`;
  const d = Math.floor(h / 24);
  return `${d} day${d === 1 ? "" : "s"} ago`;
}

function SettingsCard({ data }: { data: Overview }) {
  const qc = useQueryClient();
  const [f, setF] = useState({ enabled: true, time: "13:00", keep: 30, copy_to: "" });
  const [busy, setBusy] = useState(false);
  useEffect(() => setF({ copy_to: "", ...data.settings }), [data.settings]);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await api("/backups/settings", { method: "PUT", body: f });
      toast.success("Backup settings saved");
      qc.invalidateQueries({ queryKey: ["backups"] });
    } catch (err: any) {
      toast.error(err.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card className="p-5">
      <h2 className="mb-4 font-semibold">Automatic backups</h2>
      <form onSubmit={save} className="space-y-4">
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={f.enabled} onChange={(e) => setF({ ...f, enabled: e.target.checked })} />
          Back up every day
        </label>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="At" hint="If the computer is off then, it backs up when it is next on">
            <Input type="time" value={f.time} onChange={(e) => setF({ ...f, time: e.target.value })} disabled={!f.enabled} required />
          </Field>
          <Field label="Keep the last" hint="Older daily backups are deleted">
            <div className="flex items-center gap-2">
              <Input type="number" min={3} max={365} value={f.keep} onChange={(e) => setF({ ...f, keep: Number(e.target.value) })} className="w-24" required />
              <span className="text-sm text-muted">days</span>
            </div>
          </Field>
        </div>
        <Field
          label="Also copy each backup to"
          hint="A USB drive or second disk, e.g. E:\School backups. If the computer's disk fails, this copy saves the school's data. Leave empty to keep backups on this computer only."
        >
          <Input value={f.copy_to} onChange={(e) => setF({ ...f, copy_to: e.target.value })} placeholder="E:\School backups" spellCheck={false} />
        </Field>
        <Button type="submit" loading={busy}>
          <Save /> Save settings
        </Button>
      </form>
    </Card>
  );
}

export default function BackupsPage() {
  const qc = useQueryClient();
  const { can } = useAuth();
  const admin = can("backup.approve");
  const { data, isLoading } = useQuery({ queryKey: ["backups"], queryFn: () => api<Overview>("/backups"), refetchInterval: 60_000 });
  const [busy, setBusy] = useState(false);
  const [restoring, setRestoring] = useState<Item | null>(null);
  const [deleting, setDeleting] = useState<Item | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["backups"] });

  const backUpNow = async () => {
    setBusy(true);
    try {
      const b = await api<Item>("/backups", { method: "POST" });
      toast.success(`Backup made (${size(b.size)})`);
      refresh();
    } catch (e: any) {
      toast.error(e.message);
    } finally {
      setBusy(false);
    }
  };
  const uploadFile = async (file: File) => {
    const form = new FormData();
    form.append("file", file);
    const t = toast.loading("Checking the backup file…");
    try {
      await api("/backups/upload", { form });
      toast.success("Backup file added. Use Restore on it to bring the data back.", { id: t });
      refresh();
    } catch (e: any) {
      toast.error(e.message, { id: t });
    }
  };

  const last = data?.last_backup;
  const ok = data && data.warnings.length === 0;
  return (
    <>
      <PageHeader
        title="Backups"
        subtitle="Copies of all the school's data: records, fees, results, photos and attachments"
        actions={
          <>
            {admin && (
              <>
                <input ref={fileRef} type="file" accept=".zip" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) uploadFile(f); }} />
                <Button variant="outline" onClick={() => fileRef.current?.click()} disabled={!data?.supported}>
                  <Upload /> Upload a backup
                </Button>
              </>
            )}
            {can("backup.create") && (
              <Button onClick={backUpNow} loading={busy} disabled={!data?.supported}>
                <DatabaseBackup /> Back up now
              </Button>
            )}
          </>
        }
      />

      <div className="mb-5 grid gap-5 lg:grid-cols-[1fr_1.2fr]">
        <Card className="p-5">
          <div className="flex items-start gap-4">
            <div className="icon-tile grid size-12 shrink-0 place-items-center rounded-[13px] [&_svg]:relative [&_svg]:z-10" style={{ "--tile": ok ? "#22a55a" : "#f59e0b" } as CSSProperties}>
              {ok ? <ShieldCheck className="size-6" /> : <AlertTriangle className="size-6" />}
            </div>
            <div className="min-w-0">
              <p className="text-lg font-semibold">{isLoading ? "…" : last ? `Last backup ${ago(last)}` : "No backups yet"}</p>
              <p className="text-sm text-muted">
                {data?.settings.enabled ? `Automatic: every day at ${data.settings.time}, last ${data.settings.keep} kept` : "Automatic backups are off"}
              </p>
            </div>
          </div>
          {data && data.warnings.length > 0 && (
            <ul className="mt-4 space-y-2">
              {data.warnings.map((w) => (
                <li key={w} role="alert" className="flex gap-2 rounded-lg bg-amber-500/10 px-3 py-2 text-sm text-amber-700 dark:text-amber-300">
                  <AlertTriangle className="mt-0.5 size-4 shrink-0" /> {w}
                </li>
              ))}
            </ul>
          )}
          {admin && data?.folder && (
            <dl className="mt-4 space-y-2 text-sm">
              <div>
                <dt className="text-muted">Saved on this computer in</dt>
                <dd className="font-mono text-xs break-all">{data.folder}</dd>
              </div>
              {data.settings.copy_to && (
                <div>
                  <dt className="text-muted">Also copied to</dt>
                  <dd className="flex items-center gap-2">
                    <span className="font-mono text-xs break-all">{data.settings.copy_to}</span>
                    {data.last_copy?.ok && <Badge tone="success">reachable</Badge>}
                  </dd>
                </div>
              )}
            </dl>
          )}
          {data && !data.settings.copy_to && admin && data.supported && (
            <p className="mt-4 flex gap-2 rounded-lg bg-surface-2/60 px-3 py-2 text-xs text-muted">
              <HardDriveUpload className="size-4 shrink-0" />
              Backups on the same computer do not help if its disk fails or it is stolen. Set a USB drive below, or download a backup now and then.
            </p>
          )}
        </Card>
        {admin && data?.supported && <SettingsCard data={data} />}
      </div>

      <DataTable
        rows={data?.items}
        loading={isLoading}
        rowKey={(r) => r.name}
        empty="No backups yet. Click Back up now to make the first one."
        columns={[
          { key: "c", header: "Made", cell: (r) => <span className="whitespace-nowrap">{when(r.created)}</span>, sortValue: (r) => r.created },
          { key: "k", header: "Type", cell: (r) => <Badge tone={KIND[r.kind]?.tone ?? "neutral"}>{KIND[r.kind]?.label ?? r.kind}</Badge> },
          { key: "s", header: "Size", align: "right", cell: (r) => <span className="num whitespace-nowrap">{size(r.size)}</span>, sortValue: (r) => r.size },
          { key: "v", header: "Version", cell: (r) => <span className="num text-xs text-muted">{r.version ?? "—"}</span> },
          ...(data?.settings.copy_to ? [{ key: "u", header: "Copied", cell: (r: Item) => (r.copied ? <Badge tone="success">Yes</Badge> : <span className="text-xs text-muted">Not yet</span>) }] : []),
          ...(admin
            ? [{
                key: "a",
                header: "",
                align: "right" as const,
                cell: (r: Item) => (
                  <div className="flex justify-end gap-1">
                    <Button size="sm" variant="ghost" onClick={() => openFile(`/backups/${r.name}/download`, { download: r.name }).catch((e) => toast.error(e.message))}>
                      <Download /> Download
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setRestoring(r)}>
                      <RotateCcw /> Restore
                    </Button>
                    <Button size="icon-sm" variant="ghost" aria-label="Delete backup" onClick={() => setDeleting(r)}>
                      <Trash2 />
                    </Button>
                  </div>
                ),
              }]
            : []),
        ]}
      />

      <ConfirmDialog
        open={!!restoring}
        onOpenChange={(o) => !o && setRestoring(null)}
        title="Restore this backup?"
        danger
        confirmLabel="Restore"
        message={
          restoring && (
            <div className="space-y-2">
              <p>
                All of the school's current data will be replaced with the backup from <b>{when(restoring.created)}</b>
                {restoring.school ? ` (${restoring.school})` : ""}. Anything entered after that time will no longer show.
              </p>
              <p className="text-muted">A copy of the data as it is now is saved first, so this can be undone by restoring that copy. Some people may need to sign in again.</p>
            </div>
          )
        }
        onConfirm={async () => {
          try {
            await api(`/backups/${restoring!.name}/restore`, { method: "POST" });
            toast.success("Data restored");
            setTimeout(() => window.location.assign("/"), 900);
          } catch (e: any) {
            toast.error(e.message);
            throw e;
          }
        }}
      />
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title="Delete this backup?"
        danger
        confirmLabel="Delete"
        message={deleting && <p>The backup from {when(deleting.created)} will be deleted from this computer. A copy already on the USB drive or other folder is kept.</p>}
        onConfirm={async () => {
          try {
            await api(`/backups/${deleting!.name}`, { method: "DELETE" });
            toast.success("Backup deleted");
            setDeleting(null);
            refresh();
          } catch (e: any) {
            toast.error(e.message);
            throw e;
          }
        }}
      />
    </>
  );
}
