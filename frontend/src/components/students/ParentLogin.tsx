/** Staff: give a guardian a parent-portal sign-in, reset its password, or switch it off. */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, KeyRound, Smartphone, UserX } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Badge } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";
import { fmtDate } from "@/lib/utils";

type Account = {
  guardian_id: number; guardian: string; phone: string; children: string[];
  account: { user_id: number; username: string; is_active: boolean; last_login_at: string | null; must_change_password: boolean } | null;
  temporary_password?: string;
};

export function ParentLogin({ guardianId }: { guardianId: number }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [issued, setIssued] = useState<Account | null>(null);
  const [disable, setDisable] = useState(false);
  const q = useQuery({ queryKey: ["portal-account", guardianId], queryFn: () => api<Account>(`/portal-accounts/${guardianId}`), enabled: can("users.view") });
  if (!can("users.view")) return null;
  const acc = q.data?.account;
  const issue = async () => {
    setBusy(true);
    try {
      const r = await api<Account>(`/portal-accounts/${guardianId}`, { body: {} });
      setIssued(r);
      setOpen(true);
      qc.invalidateQueries({ queryKey: ["portal-account", guardianId] });
      qc.invalidateQueries({ queryKey: ["student"] });
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const address = window.location.origin;
  const slip = issued?.account
    ? `${issued.guardian}\nParent portal: ${address}\nUsername: ${issued.account.username}\nPassword: ${issued.temporary_password}\n(Choose your own password after signing in.)`
    : "";
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2">
      {acc ? (
        <>
          <Badge tone={acc.is_active ? "info" : "neutral"}><Smartphone className="size-3" /> {acc.username}{!acc.is_active && " (off)"}</Badge>
          <span className="text-xs text-muted">{acc.last_login_at ? `Last sign-in ${fmtDate(acc.last_login_at)}` : "Never signed in"}</span>
          {can("users.create") && <Button size="sm" variant="outline" loading={busy} onClick={issue}><KeyRound /> {acc.is_active ? "New password" : "Switch on"}</Button>}
          {acc.is_active && can("users.edit") && <Button size="sm" variant="ghost" onClick={() => setDisable(true)}><UserX /> Switch off</Button>}
        </>
      ) : can("users.create") && (
        <Button size="sm" variant="soft" loading={busy} onClick={issue}><Smartphone /> Give parent app sign-in</Button>
      )}
      <Dialog open={open} onOpenChange={(o) => { setOpen(o); if (!o) setIssued(null); }} title="Parent sign-in" size="sm"
        description="Give these details to the parent. The password is shown only now."
        footer={<>
          <Button variant="outline" onClick={async () => { await navigator.clipboard?.writeText(slip).catch(() => undefined); toast.success("Copied"); }}><Copy /> Copy</Button>
          <Button onClick={() => setOpen(false)}>Done</Button>
        </>}>
        {issued?.account && (
          <div className="grid gap-3 text-sm">
            <p><span className="text-muted">Parent:</span> {issued.guardian} <span className="num text-muted">({issued.phone})</span></p>
            <p><span className="text-muted">Children:</span> {issued.children.join(", ")}</p>
            <div className="grid gap-2 rounded-[12px] bg-surface-2/60 p-3">
              <p><span className="text-muted">Open on the phone:</span> <b className="break-all">{address}</b></p>
              <p><span className="text-muted">Username:</span> <b className="num select-all">{issued.account.username}</b></p>
              <p><span className="text-muted">Password:</span> <b className="num select-all text-lg tracking-wider">{issued.temporary_password}</b></p>
            </div>
            <p className="text-xs text-muted">The parent is asked to choose their own password after signing in. On the phone they can tap the browser menu → "Add to Home screen" to get the app icon.</p>
          </div>
        )}
      </Dialog>
      <ConfirmDialog open={disable} onOpenChange={setDisable} title="Switch off parent sign-in?" danger confirmLabel="Switch off"
        message="The parent is signed out and can no longer open the portal. You can switch it on again later with a new password."
        onConfirm={async () => {
          try {
            await api(`/portal-accounts/${guardianId}`, { method: "DELETE" });
            qc.invalidateQueries({ queryKey: ["portal-account", guardianId] });
            toast.success("Parent sign-in switched off");
          } catch (e) { toast.error(errMsg(e)); throw e; }
        }} />
    </div>
  );
}
