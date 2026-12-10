import { KeyRound } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Badge, Card, CardContent, CardHeader, CardTitle, Field, Input, PageHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";

export default function AccountPage() {
  const { me, logout } = useAuth();
  const nav = useNavigate();
  const [f, setF] = useState({ current: "", next: "", confirm: "" });
  const [busy, setBusy] = useState(false);
  const strong = f.next.length >= 8 && /\d/.test(f.next) && /[a-z]/.test(f.next) && /[A-Z]/.test(f.next);
  return (
    <>
      <PageHeader title="My account" />
      {me?.must_change_password && <p className="mb-4 rounded-lg bg-amber-500/10 px-4 py-3 text-sm text-amber-700 dark:text-amber-400">Your password was set by an administrator. Please choose your own password now.</p>}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader><CardTitle>Profile</CardTitle></CardHeader>
          <CardContent className="space-y-2 text-sm">
            <p><span className="text-muted">Name:</span> {me?.full_name}</p>
            <p><span className="text-muted">Username:</span> {me?.username}</p>
            <p><span className="text-muted">Campus:</span> {me?.campus.name}</p>
            <div className="flex flex-wrap gap-1">{me?.roles.map((r) => <Badge key={r} tone="primary">{r.replace(/_/g, " ")}</Badge>)}</div>
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle className="flex items-center gap-2"><KeyRound className="size-4" /> Change password</CardTitle></CardHeader>
          <CardContent className="grid gap-3">
            <Field label="Current password"><Input type="password" autoComplete="current-password" value={f.current} onChange={(e) => setF({ ...f, current: e.target.value })} /></Field>
            <Field label="New password" hint="8+ characters with upper & lower case letters and a digit" error={f.next && !strong ? "Too weak" : undefined}>
              <Input type="password" autoComplete="new-password" value={f.next} onChange={(e) => setF({ ...f, next: e.target.value })} />
            </Field>
            <Field label="Confirm new password" error={f.confirm && f.confirm !== f.next ? "Does not match" : undefined}>
              <Input type="password" autoComplete="new-password" value={f.confirm} onChange={(e) => setF({ ...f, confirm: e.target.value })} />
            </Field>
            <Button loading={busy} disabled={!f.current || !strong || f.next !== f.confirm} onClick={async () => {
              setBusy(true);
              try {
                await api("/auth/change-password", { body: { current_password: f.current, new_password: f.next } });
                toast.success("Password changed. Please sign in again.");
                await logout().catch(() => undefined);
                nav("/login");
              } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
            }}>Change password</Button>
            <p className="text-xs text-muted">All your other sessions are signed out when the password changes.</p>
          </CardContent>
        </Card>
      </div>
    </>
  );
}
