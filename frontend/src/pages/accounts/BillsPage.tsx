import { useQuery } from "@tanstack/react-query";
import { Ban, FilePlus2, HandCoins } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Badge, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { api, idempotencyKey } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { METHODS, useCategories, useMoneyAccounts } from "@/lib/finance";
import { errMsg } from "@/lib/hooks";
import { fmtDate, isoToday, money } from "@/lib/utils";
import { useFinanceRefresh } from "./AccountsPage";

const TONE: Record<string, any> = { unpaid: "danger", partial: "warning", paid: "success", cancelled: "neutral" };

export default function BillsPage() {
  const { me, can } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const refresh = useFinanceRefresh();
  const [status, setStatus] = useState("open");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [create, setCreate] = useState(false);
  const [pay, setPay] = useState<any>(null);
  const [cancel, setCancel] = useState<any>(null);
  const params = new URLSearchParams({ page: String(page), page_size: "50", ...(status && { status }), ...(q && { q }) });
  const { data, isLoading } = useQuery({ queryKey: ["fin-bills", params.toString()], queryFn: () => api<{ items: any[]; total: number }>(`/finance/bills?${params}`), placeholderData: (p) => p });
  const open = data?.items.filter((b) => b.status === "unpaid" || b.status === "partial") ?? [];
  return (
    <>
      <PageHeader title="Bills & payables" subtitle="Supplier bills the school owes. Paying a bill records the expense in the cashbook."
        actions={can("finance.create") && <Button onClick={() => setCreate(true)}><FilePlus2 /> New bill</Button>} />
      <div className="mb-4 flex flex-wrap items-end gap-2">
        <Field label="Status"><Select className="w-40" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
          <option value="open">Unpaid & partial</option><option value="">All</option><option value="paid">Paid</option><option value="cancelled">Cancelled</option></Select></Field>
        <Field label="Search"><Input className="w-56" placeholder="Vendor, bill no., description" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} /></Field>
        {status === "open" && open.length > 0 && <p className="ms-auto text-sm text-muted">Owed on this page: <b className="num text-text">{money(open.reduce((s, b) => s + Number(b.balance), 0), cur)}</b></p>}
      </div>
      <DataTable rows={data?.items} loading={isLoading} rowKey={(r: any) => r.id} total={data?.total} page={page} onPage={setPage} pageSize={50} empty="No bills"
        columns={[
          { key: "no", header: "Bill", cell: (r: any) => <div><p className="num text-xs">{r.bill_no}</p>{r.vendor_reference && <p className="text-xs text-muted">Vendor ref {r.vendor_reference}</p>}</div> },
          { key: "v", header: "Vendor", cell: (r: any) => <div><p className="font-medium">{r.vendor}</p><p className="text-xs text-muted">{r.description} · {r.category}</p></div>, sortValue: (r: any) => r.vendor },
          { key: "d", header: "Bill date", cell: (r: any) => <span className="num">{fmtDate(r.bill_date)}</span> },
          { key: "due", header: "Due", cell: (r: any) => <span className={`num ${r.overdue ? "font-medium text-danger" : ""}`}>{fmtDate(r.due_date)}</span>, sortValue: (r: any) => r.due_date },
          { key: "amt", header: "Amount", align: "right", cell: (r: any) => <span className="num">{money(r.amount, "")}</span> },
          { key: "bal", header: "Balance", align: "right", cell: (r: any) => <b className="num">{money(r.balance, "")}</b>, sortValue: (r: any) => Number(r.balance) },
          { key: "st", header: "Status", cell: (r: any) => <div><Badge tone={TONE[r.status]}>{r.overdue ? "overdue" : r.status}</Badge>{r.cancelled_reason && <p className="text-xs text-muted">{r.cancelled_reason}</p>}</div> },
          { key: "a", header: "", align: "right", cell: (r: any) => (
            <div className="flex justify-end gap-1">
              {can("finance.create") && (r.status === "unpaid" || r.status === "partial") && <Button size="sm" variant="soft" onClick={() => setPay(r)}><HandCoins /> Pay</Button>}
              {can("finance.approve") && r.status === "unpaid" && <Button size="icon-sm" variant="ghost" aria-label="Cancel bill" onClick={() => setCancel(r)}><Ban className="text-danger" /></Button>}
            </div>) },
        ]} />
      {create && <BillDialog onClose={() => setCreate(false)} onDone={refresh} />}
      {pay && <PayBillDialog bill={pay} onClose={() => setPay(null)} onDone={refresh} />}
      <ConfirmDialog open={!!cancel} onOpenChange={(o) => !o && setCancel(null)} danger requireReason title={`Cancel ${cancel?.bill_no}?`} confirmLabel="Cancel bill"
        message="Only a bill with no payments can be cancelled. It stays on record as cancelled."
        onConfirm={async (reason) => {
          try { await api(`/finance/bills/${cancel.id}/cancel`, { body: { reason } }); toast.success("Bill cancelled"); refresh(); }
          catch (e) { toast.error(errMsg(e)); throw e; }
        }} />
    </>
  );
}

function BillDialog({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const cats = useCategories();
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState({ vendor: "", vendor_reference: "", description: "", category_id: "", amount: "", bill_date: isoToday(), due_date: isoToday() });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title="New supplier bill" description="Records what the school owes. Nothing is spent until the bill is paid."
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!f.vendor || !f.category_id || !Number(f.amount) || f.description.length < 3} onClick={async () => {
        setBusy(true);
        try { const b = await api<any>("/finance/bills", { body: { ...f, category_id: Number(f.category_id), vendor_reference: f.vendor_reference || null } }); toast.success(`${b.bill_no} saved`); onDone(); onClose(); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save bill</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Vendor" required><Input value={f.vendor} onChange={set("vendor")} /></Field>
        <Field label="Vendor's bill no."><Input value={f.vendor_reference} onChange={set("vendor_reference")} /></Field>
        <Field label="Description" required className="sm:col-span-2"><Input value={f.description} onChange={set("description")} /></Field>
        <Field label="Expense category" required><Select value={f.category_id} onChange={set("category_id")}><option value="">Select…</option>{cats.data?.filter((c) => c.category_type === "expense" && !c.is_system && c.is_active).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></Field>
        <Field label="Amount" required><Input type="number" min="1" step="0.01" value={f.amount} onChange={set("amount")} /></Field>
        <Field label="Bill date" required><Input type="date" value={f.bill_date} onChange={set("bill_date")} /></Field>
        <Field label="Due date" required><Input type="date" min={f.bill_date} value={f.due_date} onChange={set("due_date")} /></Field>
      </div>
    </Dialog>
  );
}

function PayBillDialog({ bill, onClose, onDone }: { bill: any; onClose: () => void; onDone: () => void }) {
  const accounts = useMoneyAccounts();
  const [key] = useState(idempotencyKey);
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState({ account_id: "", amount: bill.balance, paid_on: isoToday(), method: "", reference: "" });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const over = Number(f.amount) > Number(bill.balance);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={`Pay ${bill.bill_no} · ${bill.vendor}`} description={`Balance due ${money(bill.balance)}`}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!f.account_id || !Number(f.amount) || over} onClick={async () => {
        setBusy(true);
        try { const r = await api<any>(`/finance/bills/${bill.id}/pay`, { body: { ...f, account_id: Number(f.account_id), method: f.method || null, reference: f.reference || null, idempotency_key: key } }); toast.success(`Paid · ${r.voucher_no}`); onDone(); onClose(); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Record payment</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Paid from" required><Select value={f.account_id} onChange={set("account_id")}><option value="">Select…</option>{accounts.data?.filter((a) => a.is_active).map((a) => <option key={a.id} value={a.id}>{a.name} ({money(a.balance, "")})</option>)}</Select></Field>
        <Field label="Amount" required error={over ? "More than the balance due" : undefined}><Input type="number" min="1" step="0.01" value={f.amount} onChange={set("amount")} /></Field>
        <Field label="Date" required><Input type="date" max={isoToday()} value={f.paid_on} onChange={set("paid_on")} /></Field>
        <Field label="Method"><Select value={f.method} onChange={set("method")}><option value="">—</option>{METHODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></Field>
        <Field label="Reference / cheque no." className="sm:col-span-2"><Input value={f.reference} onChange={set("reference")} /></Field>
      </div>
    </Dialog>
  );
}
