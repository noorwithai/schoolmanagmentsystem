import * as Tabs from "@radix-ui/react-tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowDownToLine, ArrowUpFromLine, Boxes, ClipboardList, Download, PackagePlus, Pencil, Printer, Scale } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Empty, Field, Input, PageHeader, Select, StatCard, Textarea } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useMoneyAccounts, useCategories } from "@/lib/finance";
import { errMsg, useSectionOptions } from "@/lib/hooks";
import { useEmployees } from "@/lib/staff";
import { fmtDate, isoToday, money, titleCase } from "@/lib/utils";
import { tabCls } from "@/pages/exams/ExamDetailPage";

type Item = { id: number; code: string; name: string; category_id: number | null; category: string | null; unit: string; location: string | null;
  reorder_level: string; quantity: string; avg_cost: string; value: string; low: boolean; description: string | null; is_active: boolean };
type Move = { id: number; movement_no: string; item: string; unit: string; on_date: string; reason: string; quantity: string; balance_after: string;
  unit_cost: string | null; value: string | null; supplier: string | null; reference: string | null; issued_to: string | null; notes: string | null; paid: boolean };

const UNITS = ["pcs", "box", "pack", "ream", "dozen", "set", "kg", "litre", "metre", "roll", "bottle", "pair"];
const REASONS: Record<string, string> = { opening: "Opening stock", purchase: "Purchase", donation: "Donation", returned: "Returned to store", issue: "Issued",
  damaged: "Damaged", lost: "Lost", disposed: "Disposed", count: "Stock count adjustment" };
const qty = (v: string | number) => Number(v).toLocaleString("en-PK", { maximumFractionDigits: 2 });

function useInvRefresh() {
  const qc = useQueryClient();
  return () => ["inv-summary", "inv-items", "inv-moves", "inv-item"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
}

export default function InventoryPage() {
  const { me, can } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const s = useQuery({ queryKey: ["inv-summary"], queryFn: () => api<any>("/inventory/summary") });
  return (
    <>
      <PageHeader title="Inventory" subtitle="School store: stock received, issued and written off. Stock can never go below zero."
        actions={<>
          {can("inventory.print") && <Button variant="outline" onClick={() => openFile("/inventory/count-sheet.pdf").catch((e) => toast.error(errMsg(e)))}><Printer /> Stock count sheet</Button>}
          {can("inventory.export") && <Button variant="outline" onClick={() => openFile("/inventory/export/stock.xlsx", { download: "stock.xlsx" }).catch((e) => toast.error(errMsg(e)))}><Download /> Stock (Excel)</Button>}
        </>} />
      <div className="mb-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard loading={s.isLoading} label="Items" value={s.data?.items ?? 0} icon={<Boxes />} />
        <StatCard loading={s.isLoading} label="Low stock" value={s.data?.low_stock ?? 0} icon={<AlertTriangle />} tone={s.data?.low_stock ? "warning" : "success"} hint={`${s.data?.out_of_stock ?? 0} out of stock`} />
        <StatCard loading={s.isLoading} label="Stock value" value={money(s.data?.stock_value, cur)} icon={<Scale />} tone="info" hint="At average cost" />
        <StatCard loading={s.isLoading} label="Issued this month" value={s.data?.movements_this_month?.issue ?? 0} icon={<ArrowUpFromLine />} tone="primary" hint={`${s.data?.movements_this_month?.purchase ?? 0} purchases`} />
      </div>
      <Tabs.Root defaultValue="stock">
        <Tabs.List className="mb-4 flex gap-1 border-b border-border">
          <Tabs.Trigger value="stock" className={tabCls}>Stock</Tabs.Trigger>
          <Tabs.Trigger value="moves" className={tabCls}>Stock register</Tabs.Trigger>
        </Tabs.List>
        <Tabs.Content value="stock"><StockTab /></Tabs.Content>
        <Tabs.Content value="moves"><MovesTab /></Tabs.Content>
      </Tabs.Root>
    </>
  );
}

function StockTab() {
  const { can } = useAuth();
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("");
  const [low, setLow] = useState(false);
  const [edit, setEdit] = useState<Partial<Item> | null>(null);
  const [move, setMove] = useState<{ item: Item; mode: "in" | "out" | "count" } | null>(null);
  const [open, setOpen] = useState<Item | null>(null);
  const cats = useQuery({ queryKey: ["inv-cats"], queryFn: () => api<any[]>("/inventory/categories") });
  const params = new URLSearchParams({ ...(q && { search: q }), ...(cat && { category_id: cat }), ...(low && { low: "true" }), page_size: "500" });
  const items = useQuery({ queryKey: ["inv-items", params.toString()], queryFn: () => api<{ items: Item[] }>(`/inventory/items?${params}`), placeholderData: (p) => p });
  return (
    <>
      <div className="mb-3 flex flex-wrap items-end gap-2">
        <Field label="Search"><Input className="w-56" placeholder="Item, code, location" value={q} onChange={(e) => setQ(e.target.value)} /></Field>
        <Field label="Category"><Select className="w-48" value={cat} onChange={(e) => setCat(e.target.value)}><option value="">All</option>{cats.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></Field>
        <label className="mb-2 flex items-center gap-2 text-sm"><input type="checkbox" checked={low} onChange={(e) => setLow(e.target.checked)} /> Low stock only</label>
        {can("inventory.create") && <Button className="ms-auto" onClick={() => setEdit({})}><PackagePlus /> New item</Button>}
      </div>
      <DataTable rows={items.data?.items} loading={items.isLoading} rowKey={(r) => r.id} onRowClick={setOpen}
        empty={<Empty icon={<Boxes />} title="No items" hint="Add the things the school keeps in its store." />}
        columns={[
          { key: "n", header: "Item", cell: (r) => <div><p className="font-medium">{r.name}</p><p className="text-xs text-muted">{r.code} · {r.category ?? "—"}{r.location ? ` · ${r.location}` : ""}</p></div>, sortValue: (r) => r.name },
          { key: "q", header: "In stock", align: "right", cell: (r) => <div><span className={`num font-medium ${r.low ? "text-danger" : ""}`}>{qty(r.quantity)} {r.unit}</span>{Number(r.reorder_level) > 0 && <p className="text-xs text-muted">re-order at {qty(r.reorder_level)}</p>}</div>, sortValue: (r) => Number(r.quantity) },
          { key: "c", header: "Avg. cost", align: "right", cell: (r) => <span className="num">{money(r.avg_cost, "")}</span> },
          { key: "v", header: "Value", align: "right", cell: (r) => <span className="num">{money(r.value, "")}</span>, sortValue: (r) => Number(r.value) },
          { key: "s", header: "", cell: (r) => r.low ? <Badge tone={Number(r.quantity) === 0 ? "danger" : "warning"}>{Number(r.quantity) === 0 ? "out of stock" : "low"}</Badge> : null },
          { key: "x", header: "", align: "right", cell: (r) => can("inventory.create") && <div className="flex justify-end gap-1" onClick={(e) => e.stopPropagation()}>
            <Button size="sm" variant="soft" onClick={() => setMove({ item: r, mode: "in" })}><ArrowDownToLine /> In</Button>
            <Button size="sm" variant="soft" disabled={Number(r.quantity) === 0} onClick={() => setMove({ item: r, mode: "out" })}><ArrowUpFromLine /> Out</Button>
            <Button size="icon-sm" variant="ghost" aria-label="Stock count" title="Stock count" onClick={() => setMove({ item: r, mode: "count" })}><ClipboardList /></Button>
          </div> },
        ]} />
      {edit && <ItemDialog item={edit} cats={cats.data ?? []} onClose={() => setEdit(null)} />}
      {move && <MoveDialog item={move.item} mode={move.mode} onClose={() => setMove(null)} />}
      {open && <ItemLedger item={open} onClose={() => setOpen(null)} onEdit={() => { setEdit(open); setOpen(null); }} />}
    </>
  );
}

function ItemDialog({ item, cats, onClose }: { item: Partial<Item>; cats: any[]; onClose: () => void }) {
  const refresh = useInvRefresh();
  const isNew = !item.id;
  const [f, setF] = useState({ name: item.name ?? "", code: item.code ?? "", category_id: item.category_id ? String(item.category_id) : "", unit: item.unit ?? "pcs",
    location: item.location ?? "", reorder_level: item.reorder_level ?? "0", description: item.description ?? "", is_active: item.is_active ?? true, opening_quantity: "", opening_unit_cost: "" });
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={isNew ? "New stock item" : `Edit ${item.name}`}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={f.name.trim().length < 2} onClick={async () => {
        setBusy(true);
        const body: any = { name: f.name, code: f.code || null, category_id: f.category_id ? Number(f.category_id) : null, unit: f.unit, location: f.location || null,
          reorder_level: f.reorder_level || "0", description: f.description || null, is_active: f.is_active };
        if (isNew) Object.assign(body, { opening_quantity: f.opening_quantity || "0", opening_unit_cost: f.opening_unit_cost || null });
        try { await api(isNew ? "/inventory/items" : `/inventory/items/${item.id}`, { method: isNew ? "POST" : "PUT", body }); toast.success("Saved"); refresh(); onClose(); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Item name" required className="sm:col-span-2"><Input value={f.name} onChange={set("name")} /></Field>
        <Field label="Code" hint={isNew ? "Leave empty to number automatically" : undefined}><Input value={f.code} onChange={set("code")} /></Field>
        <Field label="Category"><Select value={f.category_id} onChange={set("category_id")}><option value="">—</option>{cats.filter((c) => c.is_active).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></Field>
        <Field label="Unit"><Select value={f.unit} onChange={set("unit")}>{UNITS.map((u) => <option key={u}>{u}</option>)}</Select></Field>
        <Field label="Re-order when at or below" hint="0 = no alert"><Input type="number" min="0" value={f.reorder_level} onChange={set("reorder_level")} /></Field>
        <Field label="Location"><Input value={f.location} onChange={set("location")} placeholder="Store room, rack 2" /></Field>
        {isNew && <>
          <Field label="Opening quantity"><Input type="number" min="0" value={f.opening_quantity} onChange={set("opening_quantity")} /></Field>
          <Field label="Opening cost per unit"><Input type="number" min="0" value={f.opening_unit_cost} onChange={set("opening_unit_cost")} /></Field>
        </>}
        <Field label="Description" className="sm:col-span-2"><Input value={f.description} onChange={set("description")} /></Field>
        {!isNew && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> Active</label>}
      </div>
    </Dialog>
  );
}

function MoveDialog({ item, mode, onClose }: { item: Item; mode: "in" | "out" | "count"; onClose: () => void }) {
  const { can } = useAuth();
  const refresh = useInvRefresh();
  const employees = useEmployees(mode === "out" && can("employees.view"));
  const sections = useSectionOptions();
  const accounts = useMoneyAccounts(mode === "in" && can("finance.create"));
  const cats = useCategories(mode === "in" && can("finance.view"));
  const reasons = mode === "in" ? ["purchase", "donation", "returned"] : mode === "out" ? ["issue", "damaged", "lost", "disposed"] : ["count"];
  const [f, setF] = useState({ reason: reasons[0], quantity: "", on_date: isoToday(), unit_cost: "", supplier: "", reference: "", issued_to_type: "employee",
    employee_id: "", section_id: "", issued_to: "", notes: "", pay: false, account_id: "", category_id: "" });
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });
  const over = mode === "out" && Number(f.quantity) > Number(item.quantity);
  const title = { in: `Receive ${item.name}`, out: `Take out ${item.name}`, count: `Stock count: ${item.name}` }[mode];
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={title} description={`In stock: ${qty(item.quantity)} ${item.unit}`}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={f.quantity === "" || over} onClick={async () => {
        setBusy(true);
        const body: any = { item_id: item.id, reason: f.reason, quantity: f.quantity, on_date: f.on_date, notes: f.notes || null };
        if (mode === "in") Object.assign(body, { unit_cost: f.unit_cost || null, supplier: f.supplier || null, reference: f.reference || null,
          account_id: f.pay && f.account_id ? Number(f.account_id) : null, category_id: f.pay && f.category_id ? Number(f.category_id) : null });
        if (f.reason === "issue") Object.assign(body, { issued_to_type: f.issued_to_type, employee_id: f.employee_id ? Number(f.employee_id) : null,
          section_id: f.section_id ? Number(f.section_id) : null, issued_to: f.issued_to || null });
        try { const m = await api<Move>("/inventory/movements", { body }); toast.success(`${m.movement_no} saved · balance ${qty(m.balance_after)} ${item.unit}`); refresh(); onClose(); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        {mode !== "count" && <Field label="Type"><Select value={f.reason} onChange={set("reason")}>{reasons.map((r) => <option key={r} value={r}>{REASONS[r]}</option>)}</Select></Field>}
        <Field label={mode === "count" ? "Quantity counted" : "Quantity"} required error={over ? "More than in stock" : undefined}><Input type="number" min="0" step="0.01" value={f.quantity} onChange={set("quantity")} autoFocus /></Field>
        <Field label="Date"><Input type="date" max={isoToday()} value={f.on_date} onChange={set("on_date")} /></Field>
        {mode === "in" && <>
          <Field label="Cost per unit"><Input type="number" min="0" step="0.01" value={f.unit_cost} onChange={set("unit_cost")} /></Field>
          <Field label={f.reason === "donation" ? "Donated by" : "Supplier"}><Input value={f.supplier} onChange={set("supplier")} /></Field>
          <Field label="Bill / reference no."><Input value={f.reference} onChange={set("reference")} /></Field>
          {f.reason === "purchase" && can("finance.create") && <>
            <label className="flex items-center gap-2 text-sm sm:col-span-2"><input type="checkbox" checked={f.pay} onChange={(e) => setF({ ...f, pay: e.target.checked })} /> Paid now — record the expense in Accounts</label>
            {f.pay && <>
              <Field label="Paid from" required><Select value={f.account_id} onChange={set("account_id")}><option value="">Select…</option>{accounts.data?.filter((a) => a.is_active).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></Field>
              <Field label="Expense category"><Select value={f.category_id} onChange={set("category_id")}><option value="">Stationery & printing</option>{cats.data?.filter((c) => c.category_type === "expense" && !c.is_system && c.is_active && c.code !== "STATIONERY").map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></Field>
              {f.unit_cost && f.quantity && <p className="text-sm text-muted sm:col-span-2">Expense: <b className="num text-text">{money(Number(f.unit_cost) * Number(f.quantity))}</b></p>}
            </>}
          </>}
        </>}
        {f.reason === "issue" && <>
          <Field label="Issued to"><Select value={f.issued_to_type} onChange={set("issued_to_type")}><option value="employee">Staff member</option><option value="section">Class</option><option value="department">Department / office</option><option value="other">Other</option></Select></Field>
          {f.issued_to_type === "employee" && <Field label="Staff member" required><Select value={f.employee_id} onChange={set("employee_id")}><option value="">Select…</option>{employees.data?.map((e) => <option key={e.id} value={e.id}>{e.full_name}</option>)}</Select></Field>}
          {f.issued_to_type === "section" && <Field label="Class" required><Select value={f.section_id} onChange={set("section_id")}><option value="">Select…</option>{sections.options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</Select></Field>}
          {(f.issued_to_type === "department" || f.issued_to_type === "other") && <Field label="Received by" required><Input value={f.issued_to} onChange={set("issued_to")} /></Field>}
        </>}
        <Field label={["damaged", "lost", "disposed", "count"].includes(f.reason) ? "Reason" : "Notes"} required={["damaged", "lost", "disposed", "count"].includes(f.reason)} className="sm:col-span-2"><Textarea className="min-h-14" value={f.notes} onChange={set("notes")} /></Field>
      </div>
    </Dialog>
  );
}

function ItemLedger({ item, onClose, onEdit }: { item: Item; onClose: () => void; onEdit: () => void }) {
  const { can } = useAuth();
  const d = useQuery({ queryKey: ["inv-item", item.id], queryFn: () => api<any>(`/inventory/items/${item.id}`) });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="xl" title={item.name} description={`${item.code} · ${qty(d.data?.quantity ?? item.quantity)} ${item.unit} in stock · average cost ${money(item.avg_cost)}`}>
      {can("inventory.edit") && <Button className="mb-3" variant="outline" size="sm" onClick={onEdit}><Pencil /> Edit item</Button>}
      <MovesTable rows={d.data?.movements} loading={d.isLoading} />
    </Dialog>
  );
}

function MovesTable({ rows, loading, total, page, onPage }: { rows?: Move[]; loading?: boolean; total?: number; page?: number; onPage?: (p: number) => void }) {
  return (
    <DataTable rows={rows} loading={loading} rowKey={(r) => r.id} total={total} page={page} onPage={onPage} pageSize={50} dense empty="No stock movements"
      columns={[
        { key: "d", header: "Date", cell: (r) => <div><p>{fmtDate(r.on_date)}</p><p className="num text-xs text-muted">{r.movement_no}</p></div> },
        { key: "i", header: "Item", cell: (r) => r.item },
        { key: "r", header: "Type", cell: (r) => <div><Badge tone={Number(r.quantity) > 0 ? "success" : r.reason === "issue" ? "info" : "warning"}>{REASONS[r.reason] ?? titleCase(r.reason)}</Badge>
          <p className="text-xs text-muted">{[r.issued_to, r.supplier, r.reference, r.notes].filter(Boolean).join(" · ")}{r.paid ? " · paid from accounts" : ""}</p></div> },
        { key: "q", header: "Qty", align: "right", cell: (r) => <span className={`num font-medium ${Number(r.quantity) > 0 ? "text-green-700 dark:text-green-400" : ""}`}>{Number(r.quantity) > 0 ? "+" : ""}{qty(r.quantity)} {r.unit}</span> },
        { key: "b", header: "Balance", align: "right", cell: (r) => <span className="num">{qty(r.balance_after)}</span> },
        { key: "v", header: "Value", align: "right", cell: (r) => <span className="num text-muted">{r.value ? money(r.value, "") : "—"}</span> },
      ]} />
  );
}

function MovesTab() {
  const { can } = useAuth();
  const first = isoToday().slice(0, 8) + "01";
  const [f, setF] = useState({ reason: "", date_from: first, date_to: isoToday() });
  const [page, setPage] = useState(1);
  const params = new URLSearchParams({ page: String(page), ...(f.reason && { reason: f.reason }), date_from: f.date_from, date_to: f.date_to });
  const rows = useQuery({ queryKey: ["inv-moves", params.toString()], queryFn: () => api<{ items: Move[]; total: number }>(`/inventory/movements?${params}`), placeholderData: (p) => p });
  return (
    <>
      <div className="mb-3 flex flex-wrap items-end gap-2">
        <Field label="Type"><Select className="w-48" value={f.reason} onChange={(e) => { setF({ ...f, reason: e.target.value }); setPage(1); }}><option value="">All</option>{Object.entries(REASONS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
        <Field label="From"><Input type="date" value={f.date_from} onChange={(e) => { setF({ ...f, date_from: e.target.value }); setPage(1); }} /></Field>
        <Field label="To"><Input type="date" value={f.date_to} onChange={(e) => { setF({ ...f, date_to: e.target.value }); setPage(1); }} /></Field>
        {can("inventory.export") && <Button className="ms-auto" variant="outline" onClick={() => openFile(`/inventory/export/movements.xlsx?date_from=${f.date_from}&date_to=${f.date_to}`, { download: "stock-movements.xlsx" }).catch((e) => toast.error(errMsg(e)))}><Download /> Excel</Button>}
      </div>
      <MovesTable rows={rows.data?.items} loading={rows.isLoading} total={rows.data?.total} page={page} onPage={setPage} />
    </>
  );
}
