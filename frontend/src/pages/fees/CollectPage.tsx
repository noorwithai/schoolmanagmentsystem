import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Printer, Search, Wallet } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Badge, Card, CardContent, CardHeader, CardTitle, Empty, Field, Input, PageHeader, Select, Skeleton } from "@/components/ui/primitives";
import { api, idempotencyKey, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import { fmtDate, isoToday, money } from "@/lib/utils";

const METHODS = [["cash", "Cash"], ["bank", "Bank deposit"], ["easypaisa", "Easypaisa"], ["jazzcash", "JazzCash"], ["cheque", "Cheque"], ["online", "Online transfer"]];

export default function CollectPage() {
  const { me } = useAuth();
  const { t } = useI18n();
  const qc = useQueryClient();
  const cur = me?.school.currency ?? "PKR";
  const [params, setParams] = useSearchParams();
  const studentId = params.get("student");
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  useEffect(() => { const id = setTimeout(() => setDebounced(q.trim()), 250); return () => clearTimeout(id); }, [q]);
  const results = useQuery({
    queryKey: ["students", "collect", debounced],
    queryFn: () => api<{ items: any[] }>(`/students?q=${encodeURIComponent(debounced)}&page_size=8&status=all`),
    enabled: debounced.length >= 2,
  });
  const acct = useQuery({ queryKey: ["fee-account", studentId], queryFn: () => api<any>(`/fees/students/${studentId}/account`), enabled: !!studentId });
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [form, setForm] = useState({ amount: "", method: "cash", reference: "", paid_on: isoToday(), remarks: "" });
  // A fresh key per attempt: a double-click or network retry re-sends the same key and is not posted twice.
  const [key, setKey] = useState(idempotencyKey);
  const [busy, setBusy] = useState(false);
  const [last, setLast] = useState<any>(null);

  useEffect(() => {
    if (acct.data) {
      const ids = new Set<number>(acct.data.open_invoices.map((i: any) => i.id));
      setSelected(ids);
    }
  }, [acct.data]);
  const due = useMemo(() => (acct.data?.open_invoices ?? []).filter((i: any) => selected.has(i.id)).reduce((a: number, i: any) => a + Number(i.balance), 0), [acct.data, selected]);
  useEffect(() => { setForm((f) => ({ ...f, amount: due ? String(due) : "" })); }, [due]);

  const pay = async () => {
    setBusy(true);
    try {
      const r = await api<any>("/fees/payments", { body: {
        student_id: Number(studentId), amount: form.amount, method: form.method, reference: form.reference || null,
        paid_on: form.paid_on, remarks: form.remarks || null, invoice_ids: [...selected], idempotency_key: key } });
      setLast(r);
      toast.success(r.duplicate ? `Already recorded as ${r.receipt_no}` : `Received ${money(r.amount, cur)} · ${r.receipt_no}`);
      setKey(idempotencyKey());
      setForm((f) => ({ ...f, reference: "", remarks: "" }));
      qc.invalidateQueries({ queryKey: ["fee-account", studentId] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };

  return (
    <>
      <PageHeader title={t("Collect fee")} subtitle="Search a student, choose vouchers, record the payment and print the receipt" />
      <div className="grid gap-4 lg:grid-cols-3">
        <Card>
          <CardHeader><CardTitle>Find student</CardTitle></CardHeader>
          <CardContent>
            <div className="relative">
              <Search className="absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted" />
              <Input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name, admission no, phone…" className="ps-9" />
            </div>
            <ul className="mt-3 divide-y divide-border">
              {results.data?.items.map((s) => (
                <li key={s.id}>
                  <button onClick={() => { setParams({ student: String(s.id) }); setLast(null); }} className={`w-full px-2 py-2 text-start text-sm hover:bg-surface-2 ${String(s.id) === studentId ? "bg-primary-soft" : ""}`}>
                    <p className="font-medium">{s.full_name}</p>
                    <p className="text-xs text-muted">{s.admission_no} · {s.class_name} {s.section_name} · {s.father_name}</p>
                  </button>
                </li>
              ))}
              {debounced.length >= 2 && results.data?.items.length === 0 && <li className="py-3 text-sm text-muted">No students found</li>}
            </ul>
          </CardContent>
        </Card>
        <div className="space-y-4 lg:col-span-2">
          {!studentId ? <Card><Empty icon={<Wallet />} title="Select a student to collect fee" /></Card> : acct.isLoading ? <Skeleton className="h-64" /> : acct.data && (
            <>
              <Card>
                <CardHeader>
                  <div>
                    <CardTitle className="text-base">{acct.data.full_name}</CardTitle>
                    <p className="text-xs text-muted">{acct.data.admission_no} · discount {Number(acct.data.discount_percent)}%</p>
                  </div>
                  <div className="text-end">
                    <p className="text-xs text-muted">{Number(acct.data.balance) < 0 ? "Advance credit" : "Outstanding"}</p>
                    <p className={`num text-xl font-semibold ${Number(acct.data.balance) > 0 ? "text-danger" : "text-success"}`}>{money(Math.abs(Number(acct.data.balance)), cur)}</p>
                    <Link to={`/fees/students/${studentId}`} className="text-xs text-primary hover:underline">Full ledger</Link>
                  </div>
                </CardHeader>
                <CardContent>
                  {acct.data.open_invoices.length === 0 ? <p className="text-sm text-muted">No open vouchers. Any amount received now is kept as advance and applied to the next voucher.</p> : (
                    <table className="w-full text-sm">
                      <thead className="text-xs text-muted"><tr><th className="w-8" /><th className="pb-2 text-start font-medium">Voucher</th><th className="text-start font-medium">Month</th><th className="text-start font-medium">Due</th><th className="text-end font-medium">Payable</th><th className="text-end font-medium">Paid</th><th className="text-end font-medium">Balance</th></tr></thead>
                      <tbody className="divide-y divide-border">
                        {acct.data.open_invoices.map((i: any) => (
                          <tr key={i.id}>
                            <td><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={selected.has(i.id)} onChange={(e) => { const n = new Set(selected); e.target.checked ? n.add(i.id) : n.delete(i.id); setSelected(n); }} aria-label={`Select ${i.invoice_no}`} /></td>
                            <td className="num py-2">{i.invoice_no}</td><td className="num">{i.period}</td>
                            <td className="num">{fmtDate(i.due_date)} {new Date(i.due_date) < new Date(isoToday()) && <Badge tone="danger">overdue</Badge>}</td>
                            <td className="num text-end">{money(Number(i.net_amount) + Number(i.fine_amount), cur)}</td>
                            <td className="num text-end">{money(i.paid_amount, cur)}</td>
                            <td className="num text-end font-medium">{money(i.balance, cur)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </CardContent>
              </Card>
              <Card>
                <CardHeader><CardTitle>Payment</CardTitle></CardHeader>
                <CardContent className="grid gap-4 sm:grid-cols-3">
                  <Field label={`${t("Amount")} (${cur})`} required hint={due ? `Selected vouchers: ${money(due, cur)}` : undefined}>
                    <Input type="number" min={1} step="0.01" value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} className="text-lg font-semibold" />
                  </Field>
                  <Field label="Method"><Select value={form.method} onChange={(e) => setForm({ ...form, method: e.target.value })}>{METHODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></Field>
                  <Field label="Date"><Input type="date" value={form.paid_on} max={isoToday()} onChange={(e) => setForm({ ...form, paid_on: e.target.value })} /></Field>
                  {form.method !== "cash" && (
                    <Field label="Transaction / cheque reference" required className="sm:col-span-2">
                      <Input value={form.reference} onChange={(e) => setForm({ ...form, reference: e.target.value })} placeholder="e.g. Easypaisa TID" />
                    </Field>
                  )}
                  <Field label="Remarks" className={form.method === "cash" ? "sm:col-span-3" : ""}><Input value={form.remarks} onChange={(e) => setForm({ ...form, remarks: e.target.value })} /></Field>
                  <div className="flex items-center justify-end gap-2 sm:col-span-3">
                    {last && <Button variant="outline" onClick={() => openFile(`/fees/payments/${last.id}/receipt.pdf`)}><Printer /> Print receipt {last.receipt_no}</Button>}
                    <Button size="lg" onClick={pay} loading={busy} disabled={!Number(form.amount) || (form.method !== "cash" && !form.reference.trim())}>
                      <Wallet /> Receive {form.amount ? money(form.amount, cur) : ""}
                    </Button>
                  </div>
                </CardContent>
              </Card>
            </>
          )}
        </div>
      </div>
    </>
  );
}
