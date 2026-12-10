import * as Tabs from "@radix-ui/react-tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeftRight, Download, Landmark, MinusCircle, Pencil, PlusCircle, Printer, RotateCcw, Scale, TrendingDown, TrendingUp, Wallet } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, CardHeader, CardTitle, Field, Input, PageHeader, Select, StatCard } from "@/components/ui/primitives";
import { api, idempotencyKey, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { METHODS, SOURCE_LABEL, monthStart, useCategories, useMoneyAccounts, type CategoryT, type EntryT, type MoneyAccountT } from "@/lib/finance";
import { errMsg } from "@/lib/hooks";
import { fmtDate, isoToday, money, titleCase } from "@/lib/utils";

const tabCls = "border-b-2 border-transparent px-3 py-2 text-sm text-muted data-[state=active]:border-primary data-[state=active]:font-medium data-[state=active]:text-primary";

export function useFinanceRefresh() {
  const qc = useQueryClient();
  return () => {
    for (const k of ["fin-accounts", "fin-summary", "cashbook", "fin-entries", "fin-bills", "fin-report", "dashboard"]) qc.invalidateQueries({ queryKey: [k] });
  };
}

export default function AccountsPage() {
  const { me, can } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const summary = useQuery({ queryKey: ["fin-summary"], queryFn: () => api<any>("/finance/reports/summary") });
  const [entry, setEntry] = useState<"income" | "expense" | null>(null);
  const [transfer, setTransfer] = useState(false);
  const s = summary.data;
  return (
    <>
      <PageHeader title="Accounts" subtitle="Cashbook, bank and petty cash balances. Fee receipts and salaries post here automatically."
        actions={can("finance.create") && <>
          <Button variant="outline" onClick={() => setEntry("income")}><PlusCircle /> Record income</Button>
          <Button variant="outline" onClick={() => setEntry("expense")}><MinusCircle /> Record expense</Button>
          <Button onClick={() => setTransfer(true)}><ArrowLeftRight /> Transfer</Button>
        </>} />
      <div className="mb-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard loading={summary.isLoading} label="Cash & bank balance" value={money(s?.total_balance, cur)} icon={<Landmark />} hint={`${s?.accounts.filter((a: any) => a.is_active).length ?? 0} active accounts`} />
        <StatCard loading={summary.isLoading} label="Income this month" value={money(s?.month.income, cur)} icon={<TrendingUp />} tone="success" hint={`Year to date ${money(s?.year.income, cur)}`} />
        <StatCard loading={summary.isLoading} label="Expenses this month" value={money(s?.month.expenses, cur)} icon={<TrendingDown />} tone="warning" hint={`Year to date ${money(s?.year.expenses, cur)}`} />
        <StatCard loading={summary.isLoading} label="Surplus this month" value={money(s?.month.surplus, cur)} icon={<Scale />} tone={Number(s?.month.surplus) < 0 ? "danger" : "info"} hint={`Year to date ${money(s?.year.surplus, cur)}`} />
      </div>
      <Tabs.Root defaultValue="overview">
        <Tabs.List className="mb-4 flex gap-1 border-b border-border no-print">
          <Tabs.Trigger value="overview" className={tabCls}>Balances</Tabs.Trigger>
          <Tabs.Trigger value="cashbook" className={tabCls}>Cashbook</Tabs.Trigger>
          {can("finance.edit") && <Tabs.Trigger value="setup" className={tabCls}>Accounts & categories</Tabs.Trigger>}
        </Tabs.List>
        <Tabs.Content value="overview"><Overview s={s} cur={cur} /></Tabs.Content>
        <Tabs.Content value="cashbook"><Cashbook /></Tabs.Content>
        {can("finance.edit") && <Tabs.Content value="setup"><Setup /></Tabs.Content>}
      </Tabs.Root>
      {entry && <EntryDialog kind={entry} onClose={() => setEntry(null)} />}
      {transfer && <TransferDialog onClose={() => setTransfer(false)} />}
    </>
  );
}

function Overview({ s, cur }: { s: any; cur: string }) {
  if (!s) return null;
  const aging = s.receivable.fee_aging ?? {};
  return (
    <div className="grid gap-4 xl:grid-cols-3">
      <Card className="xl:col-span-2">
        <CardHeader><CardTitle>Money accounts</CardTitle></CardHeader>
        <CardContent>
          <ul className="divide-y divide-border">
            {s.accounts.map((a: MoneyAccountT) => (
              <li key={a.id} className="flex items-center gap-3 py-2.5 text-sm">
                <Wallet className="size-4 text-muted" />
                <div className="flex-1">
                  <p className="font-medium">{a.name} {!a.is_active && <Badge>inactive</Badge>}</p>
                  <p className="text-xs text-muted">{titleCase(a.account_type)}{a.bank_name && ` · ${a.bank_name}`}{a.receives_methods.length > 0 && ` · receives ${a.receives_methods.map(titleCase).join(", ")}`}</p>
                </div>
                <span className={`num font-semibold ${Number(a.balance) < 0 ? "text-danger" : ""}`}>{money(a.balance, cur)}</span>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Receivable & payable</CardTitle></CardHeader>
        <CardContent className="space-y-4 text-sm">
          <div>
            <p className="mb-1 text-xs font-medium text-muted">TO RECEIVE</p>
            <Row label="Fees outstanding" value={money(s.receivable.fees, cur)} />
            <ul className="ms-3 border-s border-border ps-3 text-xs text-muted">
              {[["not_due", "Not yet due"], ["0-30", "1–30 days late"], ["31-60", "31–60 days"], ["61-90", "61–90 days"], ["90+", "Over 90 days"]].map(([k, l]) => (
                <li key={k} className="flex justify-between py-0.5"><span>{l}</span><span className="num">{money(aging[k], cur)}</span></li>
              ))}
            </ul>
            <Row label="Staff advances & loans" value={money(s.receivable.staff_advances, cur)} />
          </div>
          <div>
            <p className="mb-1 text-xs font-medium text-muted">TO PAY</p>
            <Row label={<Link className="text-primary hover:underline" to="/accounts/bills">Unpaid bills</Link>} value={money(s.payable.bills, cur)} />
            <Row label={<Link className="text-primary hover:underline" to="/payroll">Salaries approved, not paid</Link>} value={money(s.payable.salaries, cur)} />
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

function Row({ label, value }: { label: React.ReactNode; value: string }) {
  return <div className="flex justify-between py-1"><span>{label}</span><span className="num font-medium">{value}</span></div>;
}

function Cashbook() {
  const { me, can } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const refresh = useFinanceRefresh();
  const accounts = useMoneyAccounts();
  const [start, setStart] = useState(monthStart());
  const [end, setEnd] = useState(isoToday());
  const [account, setAccount] = useState("");
  const [q, setQ] = useState("");
  const [reverse, setReverse] = useState<EntryT | null>(null);
  const qs = `start=${start}&end=${end}${account ? `&account_id=${account}` : ""}`;
  const { data, isLoading, error } = useQuery({ queryKey: ["cashbook", qs], queryFn: () => api<any>(`/finance/reports/cashbook?${qs}`), retry: false });
  const rows: EntryT[] = (data?.entries ?? []).filter((e: EntryT) => !q || `${e.voucher_no} ${e.description} ${e.party ?? ""} ${e.reference ?? ""} ${e.category ?? ""}`.toLowerCase().includes(q.toLowerCase()));
  return (
    <>
      <div className="mb-4 flex flex-wrap items-end gap-2 no-print">
        <Field label="From"><Input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
        <Field label="To"><Input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
        <Field label="Account"><Select className="w-48" value={account} onChange={(e) => setAccount(e.target.value)}>
          <option value="">All accounts</option>{accounts.data?.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></Field>
        <Field label="Search"><Input className="w-52" placeholder="Voucher, party, description" value={q} onChange={(e) => setQ(e.target.value)} /></Field>
        <div className="ms-auto flex gap-2">
          {can("finance.export") && <Button variant="outline" onClick={() => openFile(`/finance/reports/cashbook?${qs}&format=xlsx`, { download: `cashbook_${start}_${end}.xlsx` }).catch((e) => toast.error(errMsg(e)))}><Download /> Excel</Button>}
          <Button variant="outline" onClick={() => window.print()}><Printer /> Print</Button>
        </div>
      </div>
      {error && <p className="mb-3 text-sm text-danger">{errMsg(error)}</p>}
      {data && (
        <div className="mb-3 grid gap-3 sm:grid-cols-4">
          {[["Opening balance", data.opening_balance], ["Money in", data.total_in], ["Money out", data.total_out], ["Closing balance", data.closing_balance]].map(([l, v]) => (
            <Card key={l} className="p-3"><p className="text-xs text-muted">{l}</p><p className="num mt-0.5 text-lg font-semibold">{money(v, cur)}</p></Card>
          ))}
        </div>
      )}
      <DataTable rows={rows} loading={isLoading} rowKey={(r) => r.id} pageSize={100} empty="No entries in this period"
        columns={[
          { key: "date", header: "Date", cell: (r) => <span className="num whitespace-nowrap">{fmtDate(r.date)}</span>, sortValue: (r) => r.date },
          { key: "v", header: "Voucher", cell: (r) => <span className="num text-xs">{r.voucher_no}</span> },
          { key: "d", header: "Details", cell: (r) => (
            <div className="max-w-md">
              <p className={r.status === "reversed" ? "line-through text-muted" : ""}>{r.description}</p>
              <p className="text-xs text-muted">{[r.category, r.party, r.source_type && SOURCE_LABEL[r.source_type], !account && r.account, r.reference].filter(Boolean).join(" · ")}</p>
              {r.status === "reversed" && <p className="text-xs text-danger">Reversed: {r.reversal_reason}</p>}
            </div>) },
          { key: "in", header: "In", align: "right", cell: (r) => Number(r.amount_in) ? <span className="num text-success">{money(r.amount_in, "")}</span> : "" },
          { key: "out", header: "Out", align: "right", cell: (r) => Number(r.amount_out) ? <span className="num">{money(r.amount_out, "")}</span> : "" },
          { key: "bal", header: "Balance", align: "right", cell: (r) => <span className="num font-medium">{money(r.balance, "")}</span> },
          { key: "act", header: "", align: "right", cell: (r) => (
            <div className="flex justify-end gap-1 no-print">
              {can("finance.print") && <Button size="icon-sm" variant="ghost" aria-label="Print voucher" onClick={() => openFile(`/finance/entries/${r.id}/voucher.pdf`)}><Printer /></Button>}
              {can("finance.approve") && r.status === "posted" && !r.source_type && <Button size="icon-sm" variant="ghost" aria-label="Reverse entry" onClick={() => setReverse(r)}><RotateCcw className="text-danger" /></Button>}
            </div>) },
        ]} />
      <ConfirmDialog open={!!reverse} onOpenChange={(o) => !o && setReverse(null)} danger requireReason title={`Reverse ${reverse?.voucher_no}?`} confirmLabel="Reverse entry"
        message="Nothing is deleted. A mirror entry is added that cancels this one, both stay in the cashbook and the audit log. A transfer is reversed on both accounts. Fee receipts and salaries are corrected from their own screens."
        onConfirm={async (reason) => {
          try { await api(`/finance/entries/${reverse!.id}/reverse`, { body: { reason } }); toast.success("Entry reversed"); refresh(); }
          catch (e) { toast.error(errMsg(e)); throw e; }
        }} />
    </>
  );
}

export function EntryDialog({ kind, onClose }: { kind: "income" | "expense"; onClose: () => void }) {
  const accounts = useMoneyAccounts();
  const cats = useCategories();
  const refresh = useFinanceRefresh();
  const [key] = useState(idempotencyKey);
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState({ account_id: "", category_id: "", amount: "", entry_date: isoToday(), description: "", party: "", method: "", reference: "" });
  const usable = (cats.data ?? []).filter((c) => c.category_type === kind && !c.is_system && c.is_active);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const submit = async () => {
    setBusy(true);
    try {
      const r = await api<any>("/finance/entries", { body: { kind, ...f, account_id: Number(f.account_id), category_id: Number(f.category_id), party: f.party || null, method: f.method || null, reference: f.reference || null, idempotency_key: key } });
      toast.success(`${r.voucher_no} recorded`);
      refresh();
      onClose();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={kind === "income" ? "Record income" : "Record expense"}
      description={kind === "income" ? "Donations, canteen rent and other income. Fee receipts are posted automatically, do not enter them here." : "Utilities, rent, repairs and other spending. Salaries are posted from Payroll."}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!f.account_id || !f.category_id || !Number(f.amount) || f.description.length < 3} onClick={submit}>Save</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Category" required><Select value={f.category_id} onChange={set("category_id")}><option value="">Select…</option>{usable.map((c: CategoryT) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></Field>
        <Field label={kind === "income" ? "Received into" : "Paid from"} required><Select value={f.account_id} onChange={set("account_id")}><option value="">Select…</option>{accounts.data?.filter((a) => a.is_active).map((a) => <option key={a.id} value={a.id}>{a.name} ({money(a.balance, "")})</option>)}</Select></Field>
        <Field label="Amount" required><Input type="number" min="1" step="0.01" value={f.amount} onChange={set("amount")} /></Field>
        <Field label="Date" required><Input type="date" max={isoToday()} value={f.entry_date} onChange={set("entry_date")} /></Field>
        <Field label="Description" required className="sm:col-span-2"><Input value={f.description} onChange={set("description")} placeholder={kind === "income" ? "e.g. Canteen rent for November" : "e.g. Electricity bill November"} /></Field>
        <Field label={kind === "income" ? "Received from" : "Paid to"}><Input value={f.party} onChange={set("party")} /></Field>
        <Field label="Method"><Select value={f.method} onChange={set("method")}><option value="">—</option>{METHODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></Field>
        <Field label="Reference / cheque no." className="sm:col-span-2"><Input value={f.reference} onChange={set("reference")} /></Field>
      </div>
    </Dialog>
  );
}

function TransferDialog({ onClose }: { onClose: () => void }) {
  const accounts = useMoneyAccounts();
  const refresh = useFinanceRefresh();
  const [key] = useState(idempotencyKey);
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState({ from_account_id: "", to_account_id: "", amount: "", entry_date: isoToday(), description: "", reference: "" });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const active = accounts.data?.filter((a) => a.is_active) ?? [];
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title="Transfer between accounts" description="Bank deposits, withdrawals and petty cash top-ups. Transfers do not count as income or expense."
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy}
        disabled={!f.from_account_id || !f.to_account_id || f.from_account_id === f.to_account_id || !Number(f.amount) || f.description.length < 3}
        onClick={async () => {
          setBusy(true);
          try {
            await api("/finance/transfers", { body: { ...f, from_account_id: Number(f.from_account_id), to_account_id: Number(f.to_account_id), reference: f.reference || null, idempotency_key: key } });
            toast.success("Transfer recorded"); refresh(); onClose();
          } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
        }}>Transfer</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="From" required><Select value={f.from_account_id} onChange={set("from_account_id")}><option value="">Select…</option>{active.map((a) => <option key={a.id} value={a.id}>{a.name} ({money(a.balance, "")})</option>)}</Select></Field>
        <Field label="To" required error={f.from_account_id && f.from_account_id === f.to_account_id ? "Choose a different account" : undefined}><Select value={f.to_account_id} onChange={set("to_account_id")}><option value="">Select…</option>{active.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></Field>
        <Field label="Amount" required><Input type="number" min="1" step="0.01" value={f.amount} onChange={set("amount")} /></Field>
        <Field label="Date" required><Input type="date" max={isoToday()} value={f.entry_date} onChange={set("entry_date")} /></Field>
        <Field label="Description" required className="sm:col-span-2"><Input value={f.description} onChange={set("description")} placeholder="e.g. Cash deposited at bank" /></Field>
        <Field label="Reference / deposit slip" className="sm:col-span-2"><Input value={f.reference} onChange={set("reference")} /></Field>
      </div>
    </Dialog>
  );
}

// ---------------------------------------------------------------- setup
function Setup() {
  const { me, can } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const accounts = useMoneyAccounts();
  const cats = useCategories();
  const [acc, setAcc] = useState<Partial<MoneyAccountT> | null>(null);
  const [cat, setCat] = useState<Partial<CategoryT> | null>(null);
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <Card>
        <CardHeader className="flex flex-row items-center justify-between"><CardTitle>Money accounts</CardTitle>
          <Button size="sm" variant="outline" onClick={() => setAcc({ account_type: "bank", receives_methods: [], is_active: true, opening_balance: "0" })}><PlusCircle /> Add account</Button></CardHeader>
        <CardContent>
          <ul className="divide-y divide-border">
            {accounts.data?.map((a) => (
              <li key={a.id} className="flex items-center gap-3 py-2 text-sm">
                <div className="flex-1"><p className="font-medium">{a.name} <span className="text-xs text-muted">({a.code})</span> {!a.is_active && <Badge>inactive</Badge>}</p>
                  <p className="text-xs text-muted">Opening {money(a.opening_balance, cur)}{a.receives_methods.length > 0 && ` · receives ${a.receives_methods.map(titleCase).join(", ")}`}</p></div>
                <Button size="icon-sm" variant="ghost" aria-label={`Edit ${a.name}`} onClick={() => setAcc(a)}><Pencil /></Button>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-xs text-muted">"Receives" decides which account a fee or salary paid by that method lands in. Changing an opening balance needs approval permission.</p>
        </CardContent>
      </Card>
      <Card>
        <CardHeader className="flex flex-row items-center justify-between"><CardTitle>Income & expense categories</CardTitle>
          <Button size="sm" variant="outline" onClick={() => setCat({ category_type: "expense", is_active: true })}><PlusCircle /> Add category</Button></CardHeader>
        <CardContent>
          <ul className="divide-y divide-border">
            {cats.data?.map((c) => (
              <li key={c.id} className="flex items-center gap-3 py-2 text-sm">
                <Badge tone={c.category_type === "income" ? "success" : c.category_type === "expense" ? "warning" : "info"}>{c.category_type}</Badge>
                <span className="flex-1">{c.name} {c.is_system && <span className="text-xs text-muted">· automatic</span>} {!c.is_active && <Badge>inactive</Badge>}</span>
                <Button size="icon-sm" variant="ghost" aria-label={`Edit ${c.name}`} onClick={() => setCat(c)}><Pencil /></Button>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
      {acc && <AccountDialog value={acc} canApprove={can("finance.approve")} onClose={() => setAcc(null)} />}
      {cat && <CategoryDialog value={cat} onClose={() => setCat(null)} />}
    </div>
  );
}

function AccountDialog({ value, canApprove, onClose }: { value: Partial<MoneyAccountT>; canApprove: boolean; onClose: () => void }) {
  const refresh = useFinanceRefresh();
  const [f, setF] = useState({ code: "", name: "", account_type: "bank", bank_name: "", account_number: "", opening_balance: "0", receives_methods: [] as string[], is_active: true, ...value } as any);
  const [busy, setBusy] = useState(false);
  const toggle = (m: string) => setF({ ...f, receives_methods: f.receives_methods.includes(m) ? f.receives_methods.filter((x: string) => x !== m) : [...f.receives_methods, m] });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={value.id ? `Edit ${value.name}` : "New money account"}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} onClick={async () => {
        setBusy(true);
        try {
          const body = { code: f.code, name: f.name, account_type: f.account_type, bank_name: f.bank_name || null, account_number: f.account_number || null, opening_balance: f.opening_balance || "0", receives_methods: f.receives_methods, is_active: f.is_active };
          await api(value.id ? `/finance/accounts/${value.id}` : "/finance/accounts", { method: value.id ? "PUT" : "POST", body });
          toast.success("Account saved"); refresh(); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Name" required><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="e.g. Meezan Bank current account" /></Field>
        <Field label="Code" required><Input value={f.code} onChange={(e) => setF({ ...f, code: e.target.value.toUpperCase() })} placeholder="e.g. MEEZAN" /></Field>
        <Field label="Type"><Select value={f.account_type} onChange={(e) => setF({ ...f, account_type: e.target.value })}>{["cash", "petty_cash", "bank", "wallet"].map((t) => <option key={t} value={t}>{titleCase(t)}</option>)}</Select></Field>
        <Field label="Opening balance" hint={value.id && !canApprove ? "Needs approval permission to change" : undefined}><Input type="number" step="0.01" value={f.opening_balance} disabled={!!value.id && !canApprove} onChange={(e) => setF({ ...f, opening_balance: e.target.value })} /></Field>
        <Field label="Bank name"><Input value={f.bank_name ?? ""} onChange={(e) => setF({ ...f, bank_name: e.target.value })} /></Field>
        <Field label="Account number"><Input value={f.account_number ?? ""} onChange={(e) => setF({ ...f, account_number: e.target.value })} /></Field>
        <div className="sm:col-span-2">
          <p className="mb-1.5 text-sm font-medium">Payments by these methods land here</p>
          <div className="flex flex-wrap gap-3">{METHODS.map(([m, l]) => <label key={m} className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={f.receives_methods.includes(m)} onChange={() => toggle(m)} /> {l}</label>)}</div>
        </div>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> Active</label>
      </div>
    </Dialog>
  );
}

function CategoryDialog({ value, onClose }: { value: Partial<CategoryT>; onClose: () => void }) {
  const qc = useQueryClient();
  const [f, setF] = useState({ code: "", name: "", name_ur: "", category_type: "expense", is_active: true, ...value } as any);
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={value.id ? `Edit ${value.name}` : "New category"}
      description={value.is_system ? "This category is filled automatically; only its name can change." : undefined}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} onClick={async () => {
        setBusy(true);
        try {
          await api(value.id ? `/finance/categories/${value.id}` : "/finance/categories", { method: value.id ? "PUT" : "POST", body: { code: f.code, name: f.name, name_ur: f.name_ur || null, category_type: f.category_type, is_active: f.is_active } });
          toast.success("Category saved"); qc.invalidateQueries({ queryKey: ["fin-categories"] }); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Name" required><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="Name (Urdu)"><Input dir="rtl" value={f.name_ur ?? ""} onChange={(e) => setF({ ...f, name_ur: e.target.value })} /></Field>
        <Field label="Code" required><Input value={f.code} disabled={!!value.is_system} onChange={(e) => setF({ ...f, code: e.target.value.toUpperCase() })} /></Field>
        <Field label="Type"><Select value={f.category_type} disabled={!!value.is_system} onChange={(e) => setF({ ...f, category_type: e.target.value })}>
          <option value="income">Income</option><option value="expense">Expense</option><option value="balance">Balance (not income or expense)</option></Select></Field>
        {!value.is_system && <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> Active</label>}
      </div>
    </Dialog>
  );
}
