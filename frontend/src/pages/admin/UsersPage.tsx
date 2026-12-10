import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Pencil, UserPlus } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Field, Input, PageHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";

type U = { id: number; username: string; full_name: string; email: string | null; phone: string | null; is_active: boolean; roles: string[]; last_login_at: string | null };

export default function UsersPage() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [edit, setEdit] = useState<Partial<U> | null>(null);
  const [temp, setTemp] = useState<{ username: string; pw: string } | null>(null);
  const users = useQuery({ queryKey: ["users", q], queryFn: () => api<{ items: U[] }>(`/users?page_size=500${q ? `&q=${encodeURIComponent(q)}` : ""}`) });
  return (
    <>
      <PageHeader title="Users" subtitle="Accounts that can sign in to this campus"
        actions={can("users.create") && <Button onClick={() => setEdit({ roles: [], is_active: true })}><UserPlus /> New user</Button>} />
      <Input className="mb-4 w-72" placeholder="Search username or name…" value={q} onChange={(e) => setQ(e.target.value)} />
      <DataTable rows={users.data?.items} loading={users.isLoading} rowKey={(r) => r.id}
        columns={[
          { key: "u", header: "Username", cell: (r) => <span className="font-medium">{r.username}</span>, sortValue: (r) => r.username },
          { key: "n", header: "Name", cell: (r) => r.full_name, sortValue: (r) => r.full_name },
          { key: "r", header: "Roles", cell: (r) => <div className="flex flex-wrap gap-1">{r.roles.map((x) => <Badge key={x} tone="primary">{x.replace(/_/g, " ")}</Badge>)}</div> },
          { key: "s", header: "Status", cell: (r) => <Badge tone={r.is_active ? "success" : "neutral"}>{r.is_active ? "Active" : "Disabled"}</Badge> },
          { key: "l", header: "Last sign-in", cell: (r) => (r.last_login_at ? new Date(r.last_login_at).toLocaleString() : "Never") },
          { key: "a", header: "", cell: (r) => can("users.edit") && <Button size="icon-sm" variant="ghost" onClick={() => setEdit(r)} aria-label="Edit"><Pencil /></Button> },
        ]} />
      {edit && <UserDialog value={edit} onClose={() => setEdit(null)} onDone={(pw, username) => { qc.invalidateQueries({ queryKey: ["users"] }); if (pw) setTemp({ pw, username: username ?? "" }); }} />}
      <Dialog open={!!temp} onOpenChange={() => setTemp(null)} title="Temporary password" size="sm"
        description="Shown only once. Give it to the user privately; they must change it at first sign-in.">
        <div className="flex items-center gap-2">
          <code className="flex-1 rounded-lg bg-surface-2 px-3 py-2 text-sm">{temp?.username} / {temp?.pw}</code>
          <Button size="icon" variant="outline" onClick={() => { navigator.clipboard.writeText(temp?.pw ?? ""); toast.success("Copied"); }} aria-label="Copy"><Copy /></Button>
        </div>
      </Dialog>
    </>
  );
}

function UserDialog({ value, onClose, onDone }: { value: Partial<U>; onClose: () => void; onDone: (pw?: string, username?: string) => void }) {
  const roles = useQuery({ queryKey: ["roles"], queryFn: () => api<{ code: string; name: string }[]>("/roles") });
  const [f, setF] = useState({ username: value.username ?? "", full_name: value.full_name ?? "", email: value.email ?? "", phone: value.phone ?? "", is_active: value.is_active ?? true, password: "" });
  const [sel, setSel] = useState(new Set(value.roles ?? []));
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open onOpenChange={onClose} title={value.id ? `Edit ${value.username}` : "New user"} size="lg"
      footer={<Button loading={busy} disabled={!f.username || !f.full_name || sel.size === 0} onClick={async () => {
        setBusy(true);
        const body = { ...f, email: f.email || null, phone: f.phone || null, password: f.password || null, role_codes: [...sel] };
        try {
          const r = await api<any>(value.id ? `/users/${value.id}` : "/users", { method: value.id ? "PUT" : "POST", body });
          toast.success("Saved"); onDone(r.temporary_password, r.username); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Username" required><Input value={f.username} disabled={!!value.id} onChange={(e) => setF({ ...f, username: e.target.value })} /></Field>
        <Field label="Full name" required><Input value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
        <Field label="Email"><Input type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
        <Field label="Phone"><Input value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} /></Field>
        <Field label={value.id ? "Reset password" : "Password"} hint={value.id ? "Leave blank to keep the current password" : "Leave blank to generate a temporary password"}>
          <Input type="password" autoComplete="new-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} />
        </Field>
        <label className="flex items-center gap-2 self-end pb-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> Account active</label>
      </div>
      <p className="mb-2 mt-4 text-xs font-medium text-muted">Roles</p>
      <div className="grid grid-cols-2 gap-1 sm:grid-cols-3">
        {roles.data?.map((r) => (
          <label key={r.code} className="flex items-center gap-2 rounded px-2 py-1 text-sm hover:bg-surface-2">
            <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={sel.has(r.code)} onChange={(e) => { const n = new Set(sel); e.target.checked ? n.add(r.code) : n.delete(r.code); setSel(n); }} /> {r.name}
          </label>
        ))}
      </div>
    </Dialog>
  );
}
