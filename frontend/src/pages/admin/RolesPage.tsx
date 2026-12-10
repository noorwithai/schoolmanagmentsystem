import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock, Plus, Save } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, Field, Input, PageHeader, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";
import { cn, titleCase } from "@/lib/utils";

type Role = { id: number; code: string; name: string; is_system: boolean; permissions: string[] };
const ACTIONS = ["view", "create", "edit", "delete", "approve", "print", "export"];

export default function RolesPage() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const roles = useQuery({ queryKey: ["roles"], queryFn: () => api<Role[]>("/roles") });
  const perms = useQuery({ queryKey: ["permissions"], queryFn: () => api<{ modules: Record<string, string[]> }>("/permissions") });
  const [active, setActive] = useState<Role | null>(null);
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [newOpen, setNewOpen] = useState(false);
  useEffect(() => { if (!active && roles.data?.[0]) setActive(roles.data[0]); }, [roles.data, active]);
  useEffect(() => { if (active) setSel(new Set(active.permissions)); }, [active]);
  if (!roles.data || !perms.data) return <Skeleton className="h-96" />;
  const locked = active?.code === "super_admin" || !can("roles.edit");
  const save = async () => {
    if (!active) return;
    setBusy(true);
    try {
      await api(`/roles/${active.id}`, { method: "PUT", body: { code: active.code, name: active.name, permissions: [...sel] } });
      toast.success("Permissions saved — they apply immediately");
      await qc.invalidateQueries({ queryKey: ["roles"] });
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <>
      <PageHeader title="Roles & permissions" subtitle="Enforced on the server for every request"
        actions={<>
          {can("roles.create") && <Button variant="outline" onClick={() => setNewOpen(true)}><Plus /> New role</Button>}
          {!locked && <Button onClick={save} loading={busy}><Save /> Save</Button>}
        </>} />
      <div className="grid gap-4 lg:grid-cols-[240px_1fr]">
        <Card className="p-2">
          {roles.data.map((r) => (
            <button key={r.id} onClick={() => setActive(r)} className={cn("flex w-full items-center justify-between rounded-lg px-3 py-2 text-start text-sm hover:bg-surface-2", active?.id === r.id && "bg-primary-soft text-primary")}>
              {r.name} <span className="num text-xs text-muted">{r.permissions.length}</span>
            </button>
          ))}
        </Card>
        <Card>
          <CardContent className="overflow-x-auto pt-4">
            {active?.code === "super_admin" && <p className="mb-3 flex items-center gap-2 text-sm text-muted"><Lock className="size-4" /> The super administrator always has every permission.</p>}
            <table className="w-full text-sm">
              <thead className="text-xs text-muted"><tr><th className="pb-2 text-start font-medium">Module</th>{ACTIONS.map((a) => <th key={a} className="px-2 pb-2 font-medium">{titleCase(a)}</th>)}</tr></thead>
              <tbody className="divide-y divide-border">
                {Object.entries(perms.data.modules).map(([m, acts]) => (
                  <tr key={m}>
                    <td className="py-1.5 font-medium">{titleCase(m)}</td>
                    {ACTIONS.map((a) => {
                      const code = `${m}.${a}`;
                      return <td key={a} className="px-2 text-center">
                        {acts.includes(a) ? <input type="checkbox" className="size-4 accent-[var(--primary)]" disabled={locked} checked={sel.has(code)} aria-label={code}
                          onChange={(e) => { const n = new Set(sel); e.target.checked ? n.add(code) : n.delete(code); setSel(n); }} /> : <span className="text-muted/40">·</span>}
                      </td>;
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
            {active?.is_system && active.code !== "super_admin" && <Badge className="mt-3" tone="info">Built-in role — you can adjust its permissions</Badge>}
          </CardContent>
        </Card>
      </div>
      <NewRole open={newOpen} onClose={() => setNewOpen(false)} onDone={() => qc.invalidateQueries({ queryKey: ["roles"] })} />
    </>
  );
}

function NewRole({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ name: "", code: "" });
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open={open} onOpenChange={onClose} title="New role" size="sm"
      footer={<Button loading={busy} disabled={!f.name || !f.code} onClick={async () => {
        setBusy(true);
        try { await api("/roles", { body: { ...f, permissions: ["dashboard.view"] } }); toast.success("Role created — now tick its permissions"); onDone(); onClose(); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Create</Button>}>
      <div className="grid gap-3">
        <Field label="Name" required><Input value={f.name} onChange={(e) => setF({ name: e.target.value, code: e.target.value.toLowerCase().replace(/[^a-z]+/g, "_").replace(/^_|_$/g, "") })} /></Field>
        <Field label="Code" hint="lowercase letters and underscores"><Input value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} /></Field>
      </div>
    </Dialog>
  );
}
