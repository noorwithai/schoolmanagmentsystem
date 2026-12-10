import { useQuery, useQueryClient } from "@tanstack/react-query";
import { HandCoins, Printer, RotateCcw, Wallet } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { toast } from "sonner";
import { RefundDialog } from "@/components/fees/FeeDialogs";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, CardHeader, CardTitle, PageHeader, Skeleton } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";
import { fmtDate, money, titleCase } from "@/lib/utils";

export default function StudentAccountPage() {
  const { id } = useParams();
  const { me, can } = useAuth();
  const qc = useQueryClient();
  const cur = me?.school.currency ?? "PKR";
  const acct = useQuery({ queryKey: ["fee-account", id], queryFn: () => api<any>(`/fees/students/${id}/account`) });
  const pays = useQuery({ queryKey: ["payments", id], queryFn: () => api<{ items: any[] }>(`/fees/payments?student_id=${id}&page_size=100`), enabled: can("fee_payments.view") });
  const refunds = useQuery({ queryKey: ["refunds", id], queryFn: () => api<any[]>(`/fees/refunds?student_id=${id}`), enabled: can("fee_payments.view") });
  const [reverse, setReverse] = useState<any>(null);
  const [refund, setRefund] = useState(false);
  const refreshAll = () => { for (const k of ["fee-account", "payments", "refunds"]) qc.invalidateQueries({ queryKey: [k, id] }); for (const k of ["fin-summary", "fin-accounts", "cashbook", "dashboard"]) qc.invalidateQueries({ queryKey: [k] }); };
  if (!acct.data) return <Skeleton className="h-64" />;
  const a = acct.data;
  const bal = Number(a.balance);
  return (
    <>
      <PageHeader title={`Fee account · ${a.full_name}`} subtitle={a.admission_no}
        actions={<>
          <Button variant="outline" asChild><Link to={`/students/${id}`}>Student profile</Link></Button>
          {bal < 0 && can("fee_payments.approve") && <Button variant="outline" onClick={() => setRefund(true)}><HandCoins /> Refund advance</Button>}
          {can("fee_payments.create") && <Button asChild><Link to={`/fees/collect?student=${id}`}><Wallet /> Collect fee</Link></Button>}
        </>} />
      <div className="mb-4 grid gap-4 sm:grid-cols-3">
        <Card className="p-4"><p className="text-xs text-muted">{bal < 0 ? "Advance credit" : "Outstanding balance"}</p><p className={`num mt-1 text-2xl font-semibold ${bal > 0 ? "text-danger" : "text-success"}`}>{money(Math.abs(bal), cur)}</p></Card>
        <Card className="p-4"><p className="text-xs text-muted">Open vouchers</p><p className="num mt-1 text-2xl font-semibold">{a.open_invoices.length}</p></Card>
        <Card className="p-4"><p className="text-xs text-muted">Effective discount</p><p className="num mt-1 text-2xl font-semibold">{Number(a.discount_percent)}%</p></Card>
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader><CardTitle>Ledger</CardTitle></CardHeader>
          <CardContent className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-xs text-muted"><tr><th className="pb-2 text-start font-medium">Date</th><th className="text-start font-medium">Description</th><th className="text-end font-medium">Debit</th><th className="text-end font-medium">Credit</th><th className="text-end font-medium">Balance</th></tr></thead>
              <tbody className="divide-y divide-border">
                {a.ledger.map((e: any, i: number) => (
                  <tr key={i}>
                    <td className="num py-2 whitespace-nowrap">{fmtDate(e.date)}</td>
                    <td><span className="text-xs text-muted">{titleCase(e.type)} · </span>{e.description}</td>
                    <td className="num text-end">{Number(e.debit) ? money(e.debit, "") : ""}</td>
                    <td className="num text-end">{Number(e.credit) ? money(e.credit, "") : ""}</td>
                    <td className="num text-end font-medium">{money(e.balance, "")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {a.ledger.length === 0 && <p className="py-6 text-center text-sm text-muted">No transactions yet.</p>}
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>Payments</CardTitle></CardHeader>
          <CardContent>
            <ul className="divide-y divide-border">
              {pays.data?.items.map((p) => (
                <li key={p.id} className="flex flex-wrap items-center gap-3 py-2.5 text-sm">
                  <div className="flex-1">
                    <p className="font-medium"><span className="num">{p.receipt_no}</span> · {money(p.amount, cur)}</p>
                    <p className="text-xs text-muted">{fmtDate(p.paid_on)} · {titleCase(p.method)}{p.reference && ` · ${p.reference}`} · by {p.received_by ?? "—"}</p>
                    {p.status === "reversed" && <p className="text-xs text-danger">Reversed: {p.reversal_reason}</p>}
                  </div>
                  <Badge tone={p.status === "posted" ? "success" : "danger"}>{p.status}</Badge>
                  <Button size="icon-sm" variant="ghost" onClick={() => openFile(`/fees/payments/${p.id}/receipt.pdf`)} aria-label="Print receipt"><Printer /></Button>
                  {p.status === "posted" && can("fee_payments.approve") && <Button size="icon-sm" variant="ghost" onClick={() => setReverse(p)} aria-label="Reverse payment"><RotateCcw className="text-danger" /></Button>}
                </li>
              ))}
            </ul>
            {pays.data?.items.length === 0 && <p className="py-6 text-center text-sm text-muted">No payments yet.</p>}
            {(refunds.data?.length ?? 0) > 0 && (
              <div className="mt-4 border-t border-border pt-3">
                <p className="mb-1 text-xs font-medium text-muted">REFUNDS</p>
                <ul className="divide-y divide-border text-sm">
                  {refunds.data!.map((r) => <li key={r.id} className="flex justify-between gap-2 py-2"><span><span className="num">{r.refund_no}</span> · {fmtDate(r.refunded_on)} · {titleCase(r.method)}<span className="block text-xs text-muted">{r.reason}</span></span><span className="num font-medium">{money(r.amount, cur)}</span></li>)}
                </ul>
              </div>
            )}
          </CardContent>
        </Card>
      </div>
      <ConfirmDialog open={!!reverse} onOpenChange={(o) => !o && setReverse(null)} danger requireReason title={`Reverse ${reverse?.receipt_no}?`} confirmLabel="Reverse payment"
        message="The payment is not deleted. A reversal entry is added to the ledger and the vouchers it paid become due again. This is recorded in the audit log."
        onConfirm={async (reason) => {
          try { await api(`/fees/payments/${reverse.id}/reverse`, { body: { reason } }); toast.success("Payment reversed"); refreshAll(); }
          catch (e) { toast.error(errMsg(e)); throw e; }
        }} />
      {refund && <RefundDialog student={{ id: Number(id), full_name: a.full_name }} credit={-bal} onClose={() => setRefund(false)} onDone={refreshAll} />}
    </>
  );
}
