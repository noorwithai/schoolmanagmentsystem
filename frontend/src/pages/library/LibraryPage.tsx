import * as Tabs from "@radix-ui/react-tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlarmClock, BookCopy, BookOpen, BookPlus, Download, HandCoins, RotateCcw, Search, Undo2, UserRound } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, CardHeader, CardTitle, Empty, Field, Input, PageHeader, Select, StatCard } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { METHODS } from "@/lib/finance";
import { errMsg } from "@/lib/hooks";
import { fmtDate, isoToday, money, titleCase } from "@/lib/utils";
import { tabCls } from "@/pages/exams/ExamDetailPage";

type Borrower = { type: "student" | "employee"; id: number; name: string; number: string; detail: string; open_loans: number; limit: number; overdue: number; unpaid_fines: string };
type Loan = { id: number; accession_no: string; title: string; author: string | null; borrower: { type: string; id: number; name: string; number: string; detail: string };
  issued_on: string; due_date: string; returned_on: string | null; renewals: number; status: string; days_overdue: number; estimated_fine: string };
type Fine = { id: number; fine_no: string; kind: string; days: number; amount: string; status: string; paid_on: string | null; method: string | null; waived_reason: string | null; title: string; accession_no: string; borrower: Loan["borrower"] };

const LOAN_TONE: Record<string, any> = { issued: "info", overdue: "danger", returned: "success", lost: "warning" };
const COPY_TONE: Record<string, any> = { available: "success", issued: "info", lost: "danger", damaged: "warning", withdrawn: "neutral" };

function useLibraryRefresh() {
  const qc = useQueryClient();
  return () => ["lib-summary", "lib-books", "lib-loans", "lib-fines", "lib-borrower", "lib-book"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
}

export default function LibraryPage() {
  const { me, can } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const s = useQuery({ queryKey: ["lib-summary"], queryFn: () => api<any>("/library/summary") });
  return (
    <>
      <PageHeader title="Library" subtitle="Catalogue, issue and return desk, overdue books and fines. Fines received are posted to Accounts."
        actions={can("library.export") && <Button variant="outline" onClick={() => openFile("/library/export/catalogue.xlsx", { download: "library-catalogue.xlsx" }).catch((e) => toast.error(errMsg(e)))}><Download /> Catalogue (Excel)</Button>} />
      <div className="mb-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard loading={s.isLoading} label="Titles / copies" value={`${s.data?.titles ?? 0} / ${s.data?.copies ?? 0}`} icon={<BookOpen />} hint={`${s.data?.copies_by_status?.available ?? 0} copies on the shelf`} />
        <StatCard loading={s.isLoading} label="On loan" value={s.data?.issued ?? 0} icon={<BookCopy />} tone="info" hint={`${s.data?.issued_today ?? 0} issued today · ${s.data?.due_today ?? 0} due today`} />
        <StatCard loading={s.isLoading} label="Overdue" value={s.data?.overdue ?? 0} icon={<AlarmClock />} tone={s.data?.overdue ? "danger" : "success"} />
        <StatCard loading={s.isLoading} label="Unpaid fines" value={money(s.data?.unpaid_fines, cur)} icon={<HandCoins />} tone="warning" />
      </div>
      <Tabs.Root defaultValue={can("library.create") ? "desk" : "catalogue"}>
        <Tabs.List className="mb-4 flex gap-1 overflow-x-auto border-b border-border">
          {can("library.create") && <Tabs.Trigger value="desk" className={tabCls}>Issue & return</Tabs.Trigger>}
          <Tabs.Trigger value="catalogue" className={tabCls}>Catalogue</Tabs.Trigger>
          <Tabs.Trigger value="loans" className={tabCls}>Loans</Tabs.Trigger>
          <Tabs.Trigger value="fines" className={tabCls}>Fines</Tabs.Trigger>
          <Tabs.Trigger value="settings" className={tabCls}>Rules</Tabs.Trigger>
        </Tabs.List>
        {can("library.create") && <Tabs.Content value="desk"><DeskTab /></Tabs.Content>}
        <Tabs.Content value="catalogue"><CatalogueTab /></Tabs.Content>
        <Tabs.Content value="loans"><LoansTab /></Tabs.Content>
        <Tabs.Content value="fines"><FinesTab /></Tabs.Content>
        <Tabs.Content value="settings"><SettingsTab /></Tabs.Content>
      </Tabs.Root>
    </>
  );
}

// ---------------------------------------------------------------- desk
function BorrowerSearch({ value, onChange }: { value: Borrower | null; onChange: (b: Borrower | null) => void }) {
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  useEffect(() => { const t = setTimeout(() => setDebounced(q.trim()), 250); return () => clearTimeout(t); }, [q]);
  const res = useQuery({ queryKey: ["lib-borrowers", debounced], queryFn: () => api<Borrower[]>(`/library/borrowers?q=${encodeURIComponent(debounced)}`), enabled: debounced.length >= 2 });
  if (value)
    return (
      <div className="flex items-start justify-between gap-3 rounded-lg border border-border bg-surface-2 p-3">
        <div className="min-w-0">
          <p className="font-medium">{value.name} <span className="text-xs text-muted">· {value.number}</span></p>
          <p className="text-xs text-muted">{value.type === "student" ? "Student" : "Staff"} · {value.detail}</p>
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            <Badge tone={value.open_loans >= value.limit ? "danger" : "neutral"}>{value.open_loans} of {value.limit} books</Badge>
            {value.overdue > 0 && <Badge tone="danger">{value.overdue} overdue</Badge>}
            {Number(value.unpaid_fines) > 0 && <Badge tone="warning">Fines {money(value.unpaid_fines)}</Badge>}
          </div>
        </div>
        <Button size="sm" variant="ghost" onClick={() => onChange(null)}>Change</Button>
      </div>
    );
  return (
    <div>
      <div className="relative"><Search className="pointer-events-none absolute start-3 top-2.5 size-4 text-muted" />
        <Input className="ps-9" placeholder="Student or staff name, admission no., employee no." value={q} onChange={(e) => setQ(e.target.value)} autoFocus /></div>
      {res.data && (
        <div className="mt-1 max-h-64 overflow-y-auto rounded-lg border border-border">
          {res.data.length === 0 && <p className="p-3 text-sm text-muted">No one found</p>}
          {res.data.map((b) => (
            <button key={`${b.type}${b.id}`} className="flex w-full items-center justify-between gap-2 border-b border-border px-3 py-2 text-start text-sm last:border-0 hover:bg-surface-2" onClick={() => { onChange(b); setQ(""); }}>
              <span><b className="font-medium">{b.name}</b> <span className="text-xs text-muted">{b.number} · {b.detail}</span></span>
              <Badge tone={b.type === "student" ? "primary" : "info"}>{b.type === "student" ? "Student" : "Staff"}</Badge>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function DeskTab() {
  const { can } = useAuth();
  const refresh = useLibraryRefresh();
  const [borrower, setBorrower] = useState<Borrower | null>(null);
  const [acc, setAcc] = useState("");
  const [due, setDue] = useState("");
  const [override, setOverride] = useState(false);
  const [busy, setBusy] = useState(false);
  const detail = useQuery({ queryKey: ["lib-borrower", borrower?.type, borrower?.id], queryFn: () => api<any>(`/library/borrowers/${borrower!.type}/${borrower!.id}`), enabled: !!borrower });
  const [ret, setRet] = useState("");
  const [found, setFound] = useState<any>(null);
  const [returning, setReturning] = useState<Loan | null>(null);
  const [collect, setCollect] = useState<Fine | null>(null);
  const b = detail.data ?? borrower;
  const issue = async () => {
    setBusy(true);
    try {
      const l = await api<Loan>("/library/loans", { body: { accession_no: acc.trim(), student_id: b!.type === "student" ? b!.id : null, employee_id: b!.type === "employee" ? b!.id : null, due_date: due || null, override } });
      toast.success(`Issued “${l.title}”, due ${fmtDate(l.due_date)}`);
      setAcc(""); setDue(""); setOverride(false); refresh();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const lookup = async () => {
    try { setFound(await api(`/library/copies/lookup?accession_no=${encodeURIComponent(ret.trim())}`)); }
    catch (e) { setFound(null); toast.error(errMsg(e)); }
  };
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader><CardTitle>Issue a book</CardTitle></CardHeader>
        <CardContent className="grid gap-3">
          <Field label="Borrower" required><BorrowerSearch value={b} onChange={setBorrower} /></Field>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Accession number" required hint="Printed inside the book"><Input value={acc} onChange={(e) => setAcc(e.target.value)} onKeyDown={(e) => e.key === "Enter" && b && acc && issue()} /></Field>
            <Field label="Due date" hint="Leave empty to use the rules"><Input type="date" min={isoToday()} value={due} onChange={(e) => setDue(e.target.value)} /></Field>
          </div>
          {can("library.approve") && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={override} onChange={(e) => setOverride(e.target.checked)} /> Allow even with overdue books or unpaid fines</label>}
          <div><Button disabled={!b || !acc.trim()} loading={busy} onClick={issue}><BookPlus /> Issue</Button></div>
          {detail.data && detail.data.loans.filter((l: Loan) => l.status === "issued" || l.status === "overdue").length > 0 && (
            <div className="rounded-lg border border-border">
              <p className="border-b border-border px-3 py-2 text-xs font-medium text-muted">Books with {detail.data.name}</p>
              {detail.data.loans.filter((l: Loan) => l.status === "issued" || l.status === "overdue").map((l: Loan) => (
                <div key={l.id} className="flex items-center justify-between gap-2 border-b border-border px-3 py-2 text-sm last:border-0">
                  <span className="min-w-0"><b className="font-medium">{l.title}</b> <span className="text-xs text-muted">#{l.accession_no} · due {fmtDate(l.due_date)}</span></span>
                  <div className="flex shrink-0 items-center gap-1">
                    <Badge tone={LOAN_TONE[l.status]}>{l.status === "overdue" ? `${l.days_overdue} days late` : "on loan"}</Badge>
                    <Button size="sm" variant="soft" onClick={() => setReturning(l)}><Undo2 /> Return</Button>
                  </div>
                </div>
              ))}
            </div>
          )}
          {detail.data && detail.data.fines.filter((f: Fine) => f.status === "unpaid").map((f: Fine) => (
            <div key={f.id} className="flex items-center justify-between rounded-lg bg-amber-500/10 px-3 py-2 text-sm">
              <span>{titleCase(f.kind)} fine for “{f.title}”: <b>{money(f.amount)}</b></span>
              <Button size="sm" variant="soft" onClick={() => setCollect(f)}><HandCoins /> Collect</Button>
            </div>
          ))}
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Return or renew</CardTitle></CardHeader>
        <CardContent className="grid gap-3">
          <div className="flex items-end gap-2">
            <Field label="Accession number" className="flex-1"><Input value={ret} onChange={(e) => setRet(e.target.value)} onKeyDown={(e) => e.key === "Enter" && ret && lookup()} /></Field>
            <Button variant="outline" disabled={!ret.trim()} onClick={lookup}><Search /> Find</Button>
          </div>
          {found && (
            <div className="rounded-lg border border-border p-3 text-sm">
              <p className="font-medium">{found.book.title}</p>
              <p className="text-xs text-muted">{found.book.author ?? "—"} · copy #{found.accession_no} · {found.condition}</p>
              {found.loan ? (
                <div className="mt-2 grid gap-2">
                  <p>With <b>{found.loan.borrower.name}</b> ({found.loan.borrower.detail}) since {fmtDate(found.loan.issued_on)}, due {fmtDate(found.loan.due_date)}</p>
                  {found.loan.status === "overdue" && <p className="text-danger">{found.loan.days_overdue} days overdue · fine {money(found.loan.estimated_fine)}</p>}
                  <div className="flex flex-wrap gap-2">
                    <Button size="sm" onClick={() => setReturning(found.loan)}><Undo2 /> Return</Button>
                    {found.loan.status !== "overdue" && <Button size="sm" variant="outline" onClick={async () => {
                      try { const l = await api<Loan>(`/library/loans/${found.loan.id}/renew`, { method: "POST" }); toast.success(`Renewed until ${fmtDate(l.due_date)}`); setFound({ ...found, loan: l }); refresh(); }
                      catch (e) { toast.error(errMsg(e)); }
                    }}><RotateCcw /> Renew</Button>}
                  </div>
                </div>
              ) : <p className="mt-2"><Badge tone={COPY_TONE[found.status]}>{found.status}</Badge> Not on loan.</p>}
            </div>
          )}
        </CardContent>
      </Card>
      {returning && <ReturnDialog loan={returning} onClose={() => setReturning(null)} onDone={(fines) => { setFound(null); setRet(""); refresh(); if (fines[0]) setCollect(fines[0]); }} />}
      {collect && <PayFineDialog fine={collect} onClose={() => setCollect(null)} onDone={refresh} />}
    </div>
  );
}

function ReturnDialog({ loan, onClose, onDone }: { loan: Loan; onClose: () => void; onDone: (fines: Fine[]) => void }) {
  const { can } = useAuth();
  const [f, setF] = useState({ condition: "good", damaged: false, damage_fine: "", remarks: "", lost: false, lost_amount: "" });
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={`Return “${loan.title}”`} description={`${loan.borrower.name} · copy #${loan.accession_no} · due ${fmtDate(loan.due_date)}`}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} onClick={async () => {
        setBusy(true);
        try {
          const r = f.lost
            ? await api<any>(`/library/loans/${loan.id}/lost`, { body: { amount: f.lost_amount === "" ? null : f.lost_amount, remarks: f.remarks || null } })
            : await api<any>(`/library/loans/${loan.id}/return`, { body: { condition: f.condition, damaged: f.damaged, damage_fine: f.damage_fine || "0", remarks: f.remarks || null } });
          toast.success(f.lost ? "Marked as lost" : r.fines.length ? `Returned · fine ${money(r.fines.reduce((s: number, x: Fine) => s + Number(x.amount), 0))}` : "Returned, no fine");
          onDone(r.fines); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>{f.lost ? "Report lost" : "Return"}</Button></>}>
      <div className="grid gap-3">
        {loan.status === "overdue" && <p className="rounded-lg bg-red-500/10 px-3 py-2 text-sm text-danger">{loan.days_overdue} days late — a late fine of about {money(loan.estimated_fine)} will be added.</p>}
        {!f.lost && <>
          <Field label="Condition now"><Select value={f.condition} onChange={(e) => setF({ ...f, condition: e.target.value })}>{["new", "good", "fair", "poor"].map((c) => <option key={c} value={c}>{titleCase(c)}</option>)}</Select></Field>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.damaged} onChange={(e) => setF({ ...f, damaged: e.target.checked })} /> Book is damaged (takes the copy off the shelf)</label>
          {f.damaged && <Field label="Damage fine"><Input type="number" min="0" value={f.damage_fine} onChange={(e) => setF({ ...f, damage_fine: e.target.value })} /></Field>}
        </>}
        {can("library.edit") && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.lost} onChange={(e) => setF({ ...f, lost: e.target.checked })} /> The book was lost</label>}
        {f.lost && <Field label="Replacement charge" hint="Empty = the book's price in the catalogue"><Input type="number" min="0" value={f.lost_amount} onChange={(e) => setF({ ...f, lost_amount: e.target.value })} /></Field>}
        <Field label="Remarks"><Input value={f.remarks} onChange={(e) => setF({ ...f, remarks: e.target.value })} /></Field>
      </div>
    </Dialog>
  );
}

function PayFineDialog({ fine, onClose, onDone }: { fine: Fine; onClose: () => void; onDone: () => void }) {
  const [method, setMethod] = useState("cash");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="sm" title={`Collect fine ${fine.fine_no}`} description={`${fine.borrower.name} · ${titleCase(fine.kind)} · “${fine.title}”`}
      footer={<><Button variant="outline" onClick={onClose}>Later</Button><Button loading={busy} onClick={async () => {
        setBusy(true);
        try { await api(`/library/fines/${fine.id}/pay`, { body: { method } }); toast.success(`Received ${money(fine.amount)}`); onDone(); onClose(); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Receive {money(fine.amount)}</Button></>}>
      <Field label="Received by"><Select value={method} onChange={(e) => setMethod(e.target.value)}>{METHODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></Field>
      <p className="mt-2 text-xs text-muted">The amount is posted to Accounts under “Library fines”.</p>
    </Dialog>
  );
}

// ---------------------------------------------------------------- catalogue
function CatalogueTab() {
  const { can } = useAuth();
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("");
  const [page, setPage] = useState(1);
  const [edit, setEdit] = useState<any>(null);
  const [open, setOpen] = useState<number | null>(null);
  const cats = useQuery({ queryKey: ["lib-cats"], queryFn: () => api<any[]>("/library/categories") });
  const params = new URLSearchParams({ page: String(page), page_size: "50", ...(q && { q }), ...(cat && { category_id: cat }) });
  const books = useQuery({ queryKey: ["lib-books", params.toString()], queryFn: () => api<{ items: any[]; total: number }>(`/library/books?${params}`), placeholderData: (p) => p });
  return (
    <>
      <div className="mb-3 flex flex-wrap items-end gap-2">
        <Field label="Search"><Input className="w-64" placeholder="Title, author, ISBN, accession no." value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} /></Field>
        <Field label="Category"><Select className="w-48" value={cat} onChange={(e) => { setCat(e.target.value); setPage(1); }}><option value="">All</option>{cats.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></Field>
        {can("library.create") && <Button className="ms-auto" onClick={() => setEdit({})}><BookPlus /> Add book</Button>}
      </div>
      <DataTable rows={books.data?.items} loading={books.isLoading} rowKey={(r: any) => r.id} total={books.data?.total} page={page} onPage={setPage} pageSize={50}
        onRowClick={(r: any) => setOpen(r.id)} empty={<Empty icon={<BookOpen />} title="No books yet" hint="Add the first title with its copies." />}
        columns={[
          { key: "t", header: "Title", cell: (r: any) => <div><p className="font-medium">{r.title}</p><p className="text-xs text-muted">{[r.author, r.publisher, r.edition].filter(Boolean).join(" · ") || "—"}</p></div>, sortValue: (r: any) => r.title },
          { key: "c", header: "Category", cell: (r: any) => r.category ?? "—" },
          { key: "s", header: "Shelf", cell: (r: any) => r.shelf ?? "—" },
          { key: "i", header: "ISBN", cell: (r: any) => <span className="num text-xs">{r.isbn ?? "—"}</span> },
          { key: "a", header: "Available", align: "right", cell: (r: any) => <span className={`num ${r.copies_available ? "" : "text-danger"}`}>{r.copies_available} / {r.copies_total}</span>, sortValue: (r: any) => r.copies_available },
        ]} />
      {edit && <BookDialog book={edit} cats={cats.data ?? []} onClose={() => setEdit(null)} />}
      {open && <BookDetail id={open} onClose={() => setOpen(null)} onEdit={(b) => { setOpen(null); setEdit(b); }} />}
    </>
  );
}

function BookDialog({ book, cats, onClose }: { book: any; cats: any[]; onClose: () => void }) {
  const refresh = useLibraryRefresh();
  const isNew = !book.id;
  const [f, setF] = useState({ title: book.title ?? "", author: book.author ?? "", publisher: book.publisher ?? "", isbn: book.isbn ?? "", edition: book.edition ?? "",
    publish_year: book.publish_year ?? "", language: book.language ?? "English", category_id: book.category_id ?? "", shelf: book.shelf ?? "", price: book.price ?? "", notes: book.notes ?? "",
    is_active: book.is_active ?? true, count: "1", accession_nos: "", source: "purchase" });
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="lg" title={isNew ? "Add book" : `Edit “${book.title}”`}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!f.title.trim()} onClick={async () => {
        setBusy(true);
        const body: any = { title: f.title, author: f.author || null, publisher: f.publisher || null, isbn: f.isbn || null, edition: f.edition || null,
          publish_year: f.publish_year ? Number(f.publish_year) : null, language: f.language, category_id: f.category_id ? Number(f.category_id) : null,
          shelf: f.shelf || null, price: f.price === "" ? null : f.price, notes: f.notes || null, is_active: f.is_active };
        if (isNew) body.copies = { count: Number(f.count) || 0, accession_nos: f.accession_nos.split(/[\s,]+/).filter(Boolean), source: f.source };
        try { await api(isNew ? "/library/books" : `/library/books/${book.id}`, { method: isNew ? "POST" : "PUT", body }); toast.success(isNew ? "Book added" : "Saved"); refresh(); onClose(); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Title" required className="sm:col-span-2"><Input value={f.title} onChange={set("title")} /></Field>
        <Field label="Author"><Input value={f.author} onChange={set("author")} /></Field>
        <Field label="Publisher"><Input value={f.publisher} onChange={set("publisher")} /></Field>
        <Field label="ISBN" hint="10 or 13 digits; checked"><Input value={f.isbn} onChange={set("isbn")} /></Field>
        <Field label="Edition"><Input value={f.edition} onChange={set("edition")} /></Field>
        <Field label="Year"><Input type="number" value={f.publish_year} onChange={set("publish_year")} /></Field>
        <Field label="Language"><Select value={f.language} onChange={set("language")}>{["English", "Urdu", "Arabic", "Punjabi", "Sindhi", "Pashto", "Other"].map((l) => <option key={l}>{l}</option>)}</Select></Field>
        <Field label="Category"><Select value={f.category_id} onChange={set("category_id")}><option value="">—</option>{cats.filter((c) => c.is_active).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></Field>
        <Field label="Shelf / rack"><Input value={f.shelf} onChange={set("shelf")} /></Field>
        <Field label="Price" hint="Used as the charge for a lost copy"><Input type="number" min="0" value={f.price} onChange={set("price")} /></Field>
        {!isNew && <label className="flex items-center gap-2 self-end pb-2 text-sm"><input type="checkbox" checked={f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> In the catalogue</label>}
        {isNew && <>
          <Field label="Number of copies"><Input type="number" min="0" max="200" value={f.count} onChange={set("count")} /></Field>
          <Field label="Source"><Select value={f.source} onChange={set("source")}><option value="purchase">Purchased</option><option value="donation">Donated</option></Select></Field>
          <Field label="Accession numbers" className="sm:col-span-2" hint="Optional. Leave empty to number the copies automatically, or list your own separated by spaces or commas."><Input value={f.accession_nos} onChange={set("accession_nos")} /></Field>
        </>}
      </div>
    </Dialog>
  );
}

function BookDetail({ id, onClose, onEdit }: { id: number; onClose: () => void; onEdit: (b: any) => void }) {
  const { can } = useAuth();
  const refresh = useLibraryRefresh();
  const b = useQuery({ queryKey: ["lib-book", id], queryFn: () => api<any>(`/library/books/${id}`) });
  const [add, setAdd] = useState("");
  const [copy, setCopy] = useState<any>(null);
  const d = b.data;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="xl" title={d?.title ?? "Book"} description={d ? [d.author, d.category, d.shelf && `shelf ${d.shelf}`, d.isbn && `ISBN ${d.isbn}`].filter(Boolean).join(" · ") : undefined}>
      {d && <div className="grid gap-4">
        <div className="flex flex-wrap items-end gap-2">
          {can("library.edit") && <Button variant="outline" onClick={() => onEdit(d)}>Edit details</Button>}
          {can("library.create") && <>
            <Field label="Add copies"><Input className="w-24" type="number" min="1" max="200" value={add} onChange={(e) => setAdd(e.target.value)} /></Field>
            <Button variant="soft" disabled={!Number(add)} onClick={async () => {
              try { const r = await api<any>(`/library/books/${id}/copies`, { body: { count: Number(add) } }); toast.success(`Added ${r.accession_nos.join(", ")}`); setAdd(""); refresh(); }
              catch (e) { toast.error(errMsg(e)); }
            }}><BookCopy /> Add</Button>
          </>}
        </div>
        <DataTable rows={d.copies} rowKey={(r: any) => r.id} dense columns={[
          { key: "a", header: "Accession", cell: (r: any) => <span className="num">{r.accession_no}</span> },
          { key: "s", header: "Status", cell: (r: any) => <Badge tone={COPY_TONE[r.status]}>{r.status}</Badge> },
          { key: "c", header: "Condition", cell: (r: any) => titleCase(r.condition) },
          { key: "l", header: "With", cell: (r: any) => r.loan ? <span>{r.loan.borrower.name} <span className="text-xs text-muted">due {fmtDate(r.loan.due_date)}</span></span> : "—" },
          { key: "x", header: "", align: "right", cell: (r: any) => can("library.edit") && r.status !== "issued" && <Button size="sm" variant="ghost" onClick={() => setCopy(r)}>Change</Button> },
        ]} />
        <div>
          <p className="mb-2 text-sm font-medium">Recent loans</p>
          <DataTable rows={d.history} rowKey={(r: any) => r.id} dense pageSize={10} empty="Never borrowed" columns={[
            { key: "b", header: "Borrower", cell: (r: any) => `${r.borrower.name} (${r.borrower.detail})` },
            { key: "a", header: "Copy", cell: (r: any) => <span className="num">{r.accession_no}</span> },
            { key: "i", header: "Issued", cell: (r: any) => fmtDate(r.issued_on) },
            { key: "r", header: "Returned", cell: (r: any) => fmtDate(r.returned_on) },
            { key: "s", header: "Status", cell: (r: any) => <Badge tone={LOAN_TONE[r.status]}>{r.status}</Badge> },
          ]} />
        </div>
      </div>}
      {copy && <CopyDialog copy={copy} onClose={() => setCopy(null)} onDone={refresh} />}
    </Dialog>
  );
}

function CopyDialog({ copy, onClose, onDone }: { copy: any; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ status: copy.status === "lost" ? "available" : copy.status, condition: copy.condition, remarks: copy.remarks ?? "" });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="sm" title={`Copy #${copy.accession_no}`}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button onClick={async () => {
        try { await api(`/library/copies/${copy.id}`, { method: "PUT", body: { ...f, remarks: f.remarks || null } }); toast.success("Saved"); onDone(); onClose(); }
        catch (e) { toast.error(errMsg(e)); }
      }}>Save</Button></>}>
      <div className="grid gap-3">
        <Field label="Status"><Select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}><option value="available">On the shelf</option><option value="damaged">Damaged (not lent)</option><option value="withdrawn">Withdrawn</option></Select></Field>
        <Field label="Condition"><Select value={f.condition} onChange={(e) => setF({ ...f, condition: e.target.value })}>{["new", "good", "fair", "poor"].map((c) => <option key={c} value={c}>{titleCase(c)}</option>)}</Select></Field>
        <Field label="Remarks"><Input value={f.remarks} onChange={(e) => setF({ ...f, remarks: e.target.value })} /></Field>
      </div>
    </Dialog>
  );
}

// ---------------------------------------------------------------- loans & fines
function LoansTab() {
  const { can } = useAuth();
  const refresh = useLibraryRefresh();
  const [status, setStatus] = useState("open");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [returning, setReturning] = useState<Loan | null>(null);
  const [remind, setRemind] = useState(false);
  const params = new URLSearchParams({ status, page: String(page), page_size: "50", ...(q && { q }) });
  const loans = useQuery({ queryKey: ["lib-loans", params.toString()], queryFn: () => api<{ items: Loan[]; total: number }>(`/library/loans?${params}`), placeholderData: (p) => p });
  return (
    <>
      <div className="mb-3 flex flex-wrap items-end gap-2">
        <Field label="Show"><Select className="w-44" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
          <option value="open">On loan</option><option value="overdue">Overdue</option><option value="returned">Returned</option><option value="lost">Lost</option><option value="all">All</option></Select></Field>
        <Field label="Search"><Input className="w-60" placeholder="Title, accession, borrower" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} /></Field>
        <div className="ms-auto flex gap-2">
          {can("library.edit") && <Button variant="outline" onClick={() => setRemind(true)}><AlarmClock /> Remind parents of overdue books</Button>}
          {can("library.export") && <Button variant="outline" onClick={() => openFile(`/library/export/loans.xlsx?status=${status}`, { download: `library-loans-${status}.xlsx` }).catch((e) => toast.error(errMsg(e)))}><Download /> Excel</Button>}
        </div>
      </div>
      <DataTable rows={loans.data?.items} loading={loans.isLoading} rowKey={(r) => r.id} total={loans.data?.total} page={page} onPage={setPage} pageSize={50} empty="No loans"
        columns={[
          { key: "t", header: "Book", cell: (r) => <div><p className="font-medium">{r.title}</p><p className="num text-xs text-muted">#{r.accession_no}</p></div> },
          { key: "b", header: "Borrower", cell: (r) => <div className="flex items-start gap-1.5"><UserRound className="mt-0.5 size-3.5 text-muted" /><div><p>{r.borrower.name}</p><p className="text-xs text-muted">{r.borrower.number} · {r.borrower.detail}</p></div></div> },
          { key: "i", header: "Issued", cell: (r) => fmtDate(r.issued_on), sortValue: (r) => r.issued_on },
          { key: "d", header: "Due", cell: (r) => <span className={r.status === "overdue" ? "font-medium text-danger" : ""}>{fmtDate(r.due_date)}</span>, sortValue: (r) => r.due_date },
          { key: "s", header: "Status", cell: (r) => <div><Badge tone={LOAN_TONE[r.status]}>{r.status === "overdue" ? `${r.days_overdue} days late` : r.status}</Badge>{r.status === "overdue" && <p className="text-xs text-muted">fine so far {money(r.estimated_fine)}</p>}{r.returned_on && <p className="text-xs text-muted">on {fmtDate(r.returned_on)}</p>}</div> },
          { key: "x", header: "", align: "right", cell: (r) => can("library.create") && (r.status === "issued" || r.status === "overdue") && <Button size="sm" variant="soft" onClick={() => setReturning(r)}><Undo2 /> Return</Button> },
        ]} />
      {returning && <ReturnDialog loan={returning} onClose={() => setReturning(null)} onDone={refresh} />}
      <ConfirmDialog open={remind} onOpenChange={setRemind} title="Remind parents?" confirmLabel="Queue reminders"
        message="Parents of students with overdue books get one SMS / WhatsApp reminder today (by their consent). Staff are not messaged."
        onConfirm={async () => { try { const r = await api<any>("/library/reminders", { method: "POST" }); toast.success(`${r.queued} reminder(s) queued`); refresh(); } catch (e) { toast.error(errMsg(e)); throw e; } }} />
    </>
  );
}

function FinesTab() {
  const { can } = useAuth();
  const refresh = useLibraryRefresh();
  const [status, setStatus] = useState("unpaid");
  const [page, setPage] = useState(1);
  const [pay, setPay] = useState<Fine | null>(null);
  const [waive, setWaive] = useState<Fine | null>(null);
  const fines = useQuery({ queryKey: ["lib-fines", status, page], queryFn: () => api<{ items: Fine[]; total: number }>(`/library/fines?status=${status}&page=${page}`), placeholderData: (p) => p });
  return (
    <>
      <div className="mb-3"><Field label="Show"><Select className="w-40" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
        <option value="unpaid">Unpaid</option><option value="paid">Paid</option><option value="waived">Waived</option><option value="all">All</option></Select></Field></div>
      <DataTable rows={fines.data?.items} loading={fines.isLoading} rowKey={(r) => r.id} total={fines.data?.total} page={page} onPage={setPage} pageSize={50} empty="No fines"
        columns={[
          { key: "n", header: "Fine", cell: (r) => <div><p className="num text-xs">{r.fine_no}</p><p className="text-xs text-muted">{titleCase(r.kind)}{r.days ? ` · ${r.days} days` : ""}</p></div> },
          { key: "b", header: "Borrower", cell: (r) => <div><p>{r.borrower.name}</p><p className="text-xs text-muted">{r.borrower.detail}</p></div> },
          { key: "t", header: "Book", cell: (r) => <span>{r.title} <span className="num text-xs text-muted">#{r.accession_no}</span></span> },
          { key: "a", header: "Amount", align: "right", cell: (r) => <b className="num">{money(r.amount, "")}</b>, sortValue: (r) => Number(r.amount) },
          { key: "s", header: "Status", cell: (r) => <div><Badge tone={r.status === "unpaid" ? "danger" : r.status === "paid" ? "success" : "neutral"}>{r.status}</Badge>
            {r.paid_on && <p className="text-xs text-muted">{fmtDate(r.paid_on)} · {r.method}</p>}{r.waived_reason && <p className="text-xs text-muted">{r.waived_reason}</p>}</div> },
          { key: "x", header: "", align: "right", cell: (r) => r.status === "unpaid" && <div className="flex justify-end gap-1">
            {can("library.create") && <Button size="sm" variant="soft" onClick={() => setPay(r)}><HandCoins /> Collect</Button>}
            {can("library.approve") && <Button size="sm" variant="ghost" onClick={() => setWaive(r)}>Waive</Button>}</div> },
        ]} />
      {pay && <PayFineDialog fine={pay} onClose={() => setPay(null)} onDone={refresh} />}
      <ConfirmDialog open={!!waive} onOpenChange={(o) => !o && setWaive(null)} requireReason title={`Waive ${waive?.fine_no}?`} confirmLabel="Waive fine"
        message={`${waive?.borrower.name} will not be charged ${money(waive?.amount)}. The reason is kept in the audit log.`}
        onConfirm={async (reason) => { try { await api(`/library/fines/${waive!.id}/waive`, { body: { reason } }); toast.success("Fine waived"); refresh(); } catch (e) { toast.error(errMsg(e)); throw e; } }} />
    </>
  );
}

// ---------------------------------------------------------------- rules
function SettingsTab() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const s = useQuery({ queryKey: ["lib-settings"], queryFn: () => api<any>("/library/settings") });
  const [f, setF] = useState<any>(null);
  useEffect(() => { if (s.data) setF(s.data); }, [s.data]);
  if (!f) return null;
  const edit = can("library.approve");
  const num = (k: string, label: string, hint?: string) => <Field label={label} hint={hint}><Input type="number" min="0" disabled={!edit} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>;
  return (
    <Card className="max-w-3xl">
      <CardContent className="grid gap-3 pt-5 sm:grid-cols-2">
        {num("loan_days_student", "Loan period for students (days)")}
        {num("loan_days_employee", "Loan period for staff (days)")}
        {num("max_books_student", "Books a student may hold")}
        {num("max_books_employee", "Books a staff member may hold")}
        {num("max_renewals", "Renewals allowed per loan")}
        {num("grace_days", "Grace days before a fine")}
        {num("fine_per_day", "Late fine per day")}
        {num("max_fine", "Maximum late fine per book", "0 = no limit")}
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" disabled={!edit} checked={f.block_when_overdue} onChange={(e) => setF({ ...f, block_when_overdue: e.target.checked })} /> No new book while one is overdue</label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" disabled={!edit} checked={f.block_unpaid_fines} onChange={(e) => setF({ ...f, block_unpaid_fines: e.target.checked })} /> No new book while a fine is unpaid</label>
        {edit && <div className="sm:col-span-2"><Button onClick={async () => {
          try { const body = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, typeof v === "boolean" || k.includes("fine") ? v : Number(v)])); await api("/library/settings", { method: "PUT", body }); toast.success("Rules saved"); qc.invalidateQueries({ queryKey: ["lib-settings"] }); }
          catch (e) { toast.error(errMsg(e)); }
        }}>Save rules</Button></div>}
      </CardContent>
    </Card>
  );
}
