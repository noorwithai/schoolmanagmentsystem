/** Parent portal: a phone-first app for parents. Everything comes from /portal, which only
 *  returns the signed-in parent's own children. */
import { useQuery } from "@tanstack/react-query";
import {
  BookOpen, Bus, CalendarDays, ChevronLeft, ChevronRight, ClipboardCheck, Download, FileText, GraduationCap,
  Home, KeyRound, Languages, LogOut, Moon, NotebookPen, Paperclip, Sun, Table2, Wallet,
} from "lucide-react";
import { lazy, Suspense, useEffect, useMemo, useState, type CSSProperties, type ReactNode } from "react";
import { Link, Navigate, Route, Routes, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Badge, Card, CardContent, Empty, Skeleton } from "@/components/ui/primitives";
import { api, fetchBlobUrl, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import { cn, fmtDate, initials, money } from "@/lib/utils";

const Account = lazy(() => import("../AccountPage"));

type Child = {
  id: number; name: string; admission_no: string; status: string; gender: string; class_name: string | null;
  roll_no: number | null; has_photo: boolean; today: string | null;
  attendance_month: { counts: Record<string, number>; marked: number; percentage: number | null };
  fee_due: string; fee_due_date: string | null;
  latest_result: { exam_id: number; exam: string; percentage: string; grade: string; result: string; section_position: number | null } | null;
};
type PortalMe = {
  guardian: { name: string; phone: string | null };
  school: { name: string; phone: string | null; currency: string };
  must_change_password: boolean;
  children: Child[];
};

export const STATUS: Record<string, { label: string; tone: "success" | "danger" | "warning" | "info" | "neutral"; dot: string }> = {
  present: { label: "Present", tone: "success", dot: "#16a34a" },
  late: { label: "Late", tone: "info", dot: "#0ea5e9" },
  absent: { label: "Absent", tone: "danger", dot: "#dc2626" },
  leave: { label: "Leave", tone: "warning", dot: "#d97706" },
  half_day: { label: "Half day", tone: "warning", dot: "#f59e0b" },
  holiday: { label: "Holiday", tone: "neutral", dot: "#94a3b8" },
};

/** Local (not UTC) dates: toISOString would shift a Pakistani midnight to the day before. */
function iso(d: Date) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function parse(v: string | Date) {
  return typeof v === "string" ? new Date(v.length === 10 ? `${v}T00:00:00` : v) : new Date(v);
}
const FORMATS: Record<string, Intl.DateTimeFormatOptions> = {
  long: { weekday: "long", day: "numeric", month: "long", year: "numeric" },
  dayMonth: { weekday: "long", day: "numeric", month: "long" },
  short: { day: "numeric", month: "short" },
  month: { month: "long", year: "numeric" },
};
function fd(v: string | Date | null | undefined, f: keyof typeof FORMATS) {
  if (!v) return "—";
  return parse(v).toLocaleDateString("en-GB", FORMATS[f]);
}

const TILES = ["#0ea5e9", "#8b5cf6", "#f59e0b", "#10b981", "#ef4444", "#6366f1"];

function usePortal() {
  return useQuery({ queryKey: ["portal", "me"], queryFn: () => api<PortalMe>("/portal/me") });
}

function useTheme() {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));
  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    localStorage.setItem("sms.theme", dark ? "dark" : "light");
  }, [dark]);
  return { dark, toggle: () => setDark((d) => !d) };
}

async function download(path: string, name: string) {
  try {
    await openFile(path, { download: name });
  } catch (e) {
    toast.error(errMsg(e));
  }
}

// ---------------------------------------------------------------- shell
export default function PortalApp() {
  const { me, logout } = useAuth();
  const { t, lang, setLang } = useI18n();
  const theme = useTheme();
  const nav = useNavigate();
  const portal = usePortal();
  const loc = useLocation();
  return (
    <div className="min-h-dvh">
      <header className="glass sticky top-0 z-30 border-b">
        <div className="mx-auto flex h-14 max-w-3xl items-center gap-2 px-3">
          <Link to="/" className="flex min-w-0 flex-1 items-center gap-2.5">
            <img src="/favicon.svg" alt="" className="size-8 shrink-0 rounded-[9px]" />
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold leading-tight">{portal.data?.school.name ?? me?.school.name}</p>
              <p className="truncate text-[11px] text-muted">{t("Parent portal")}</p>
            </div>
          </Link>
          <Button variant="ghost" size="icon" onClick={() => setLang(lang === "en" ? "ur" : "en")} aria-label="Switch language" title={lang === "en" ? "اردو" : "English"}>
            <Languages />
          </Button>
          <Button variant="ghost" size="icon" onClick={theme.toggle} aria-label="Toggle dark mode">{theme.dark ? <Sun /> : <Moon />}</Button>
          <Button variant="ghost" size="icon" onClick={() => nav("/account")} aria-label={t("Change password")} title={t("Change password")}><KeyRound /></Button>
          <Button variant="ghost" size="icon" aria-label={t("Sign out")} title={t("Sign out")} onClick={async () => { await logout().catch(() => undefined); nav("/login"); }}>
            <LogOut />
          </Button>
        </div>
      </header>
      <main className="mx-auto max-w-3xl px-3 pb-24 pt-4 sm:px-4">
        {portal.data?.must_change_password && loc.pathname !== "/account" && (
          <Link to="/account" className="mb-4 flex items-center gap-3 rounded-[14px] bg-amber-500/12 px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
            <KeyRound className="size-4 shrink-0" />
            <span className="flex-1">{t("Your password was given to you by the school. Please choose your own password now.")}</span>
            <ChevronRight className="size-4 rtl:rotate-180" />
          </Link>
        )}
        <Suspense fallback={<Skeleton className="h-40" />}>
          <Routes>
            <Route index element={<HomePage />} />
            <Route path="child/:id" element={<ChildPage />} />
            <Route path="account" element={<Account />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
      </main>
    </div>
  );
}

function Avatar({ child, size = "size-12", i = 0 }: { child: Child; size?: string; i?: number }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    let gone = false;
    let made: string | null = null;
    if (child.has_photo) fetchBlobUrl(`/portal/children/${child.id}/photo`).then((u) => { made = u; if (!gone) setUrl(u); });
    return () => { gone = true; if (made) URL.revokeObjectURL(made); };
  }, [child.id, child.has_photo]);
  if (url) return <img src={url} alt="" className={cn(size, "shrink-0 rounded-full object-cover shadow-[0_4px_12px_-4px_rgba(0,0,0,0.4)]")} />;
  return (
    <span className={cn("icon-tile grid shrink-0 place-items-center rounded-full text-sm font-bold", size)} style={{ "--tile": TILES[i % TILES.length] } as CSSProperties}>
      <span className="relative z-10">{initials(child.name)}</span>
    </span>
  );
}

// ---------------------------------------------------------------- home
function HomePage() {
  const { t } = useI18n();
  const portal = usePortal();
  const events = useQuery({ queryKey: ["portal", "calendar"], queryFn: () => api<any[]>("/portal/calendar?days=45") });
  if (portal.isLoading) return <div className="grid gap-3"><Skeleton className="h-8 w-48" /><Skeleton className="h-40" /><Skeleton className="h-40" /></div>;
  if (portal.error) return <Empty title={t("Could not load")} hint={errMsg(portal.error)} />;
  const d = portal.data!;
  const cur = d.school.currency;
  return (
    <>
      <div className="animate-rise mb-4">
        <h1 className="text-[24px] font-bold leading-tight tracking-[-0.02em]">{t("Assalam-o-Alaikum")}, {d.guardian.name.split(" ")[0]}</h1>
        <p className="text-sm text-muted">{fd(new Date(), "long")}</p>
      </div>
      {d.children.length === 0 && <Card><CardContent className="pt-5"><Empty title={t("No children linked yet")} hint={t("Ask the school office to link your children to your account.")} /></CardContent></Card>}
      <div className="grid gap-3">
        {d.children.map((c, i) => {
          const st = c.today ? STATUS[c.today] : null;
          const due = Number(c.fee_due);
          return (
            <Link key={c.id} to={`/child/${c.id}`} className="block">
              <Card className="p-4 transition-transform active:scale-[0.99]">
                <div className="flex items-center gap-3">
                  <Avatar child={c} i={i} />
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-semibold">{c.name}</p>
                    <p className="truncate text-xs text-muted">{c.class_name ?? t("Not placed in a class")}{c.roll_no ? ` · ${t("Roll")} ${c.roll_no}` : ""} · {c.admission_no}</p>
                  </div>
                  <ChevronRight className="size-5 text-muted rtl:rotate-180" />
                </div>
                <div className="mt-3 grid grid-cols-3 gap-2 text-center">
                  <Stat label={t("Today")} value={st ? <Badge tone={st.tone}>{t(st.label)}</Badge> : <span className="text-xs text-muted">{t("Not marked")}</span>} />
                  <Stat label={t("This month")} value={c.attendance_month.percentage == null ? "—" : `${c.attendance_month.percentage}%`} />
                  <Stat label={t("Fee due")} value={<span className={cn(due > 0 ? "text-red-600 dark:text-red-400" : "text-green-600 dark:text-green-400")}>{due > 0 ? money(c.fee_due, cur) : t("Paid")}</span>} />
                </div>
                {c.latest_result && (
                  <p className="mt-3 flex items-center gap-2 rounded-[10px] bg-surface-2/60 px-3 py-2 text-xs">
                    <GraduationCap className="size-4 text-primary" />
                    <span className="min-w-0 flex-1 truncate">{c.latest_result.exam}</span>
                    <b className="num">{c.latest_result.percentage}%</b>
                    <Badge tone={c.latest_result.result === "pass" ? "success" : "danger"}>{c.latest_result.grade}</Badge>
                  </p>
                )}
              </Card>
            </Link>
          );
        })}
      </div>
      <h2 className="mb-2 mt-6 flex items-center gap-2 text-sm font-semibold"><CalendarDays className="size-4" /> {t("Upcoming at school")}</h2>
      <Card><CardContent className="pt-4">
        {events.isLoading && <Skeleton className="h-16" />}
        {events.data?.length === 0 && <p className="text-sm text-muted">{t("Nothing scheduled in the next weeks.")}</p>}
        <ul className="divide-y divide-[var(--hairline)]">
          {events.data?.map((e, i) => (
            <li key={i} className="flex items-center gap-3 py-2.5 text-sm">
              <span className="num w-20 shrink-0 text-xs text-muted">{fd(e.start_date, "short")}{e.end_date !== e.start_date ? ` – ${fd(e.end_date, "short")}` : ""}</span>
              <span className="min-w-0 flex-1">{e.title}{e.is_tentative && <span className="text-xs text-muted"> ({t("tentative")})</span>}</span>
              {e.is_holiday && <Badge tone="warning">{t("Holiday")}</Badge>}
            </li>
          ))}
        </ul>
      </CardContent></Card>
      {d.school.phone && <p className="mt-6 text-center text-xs text-muted">{t("School office")}: <a className="num" href={`tel:${d.school.phone}`}>{d.school.phone}</a></p>}
    </>
  );
}

function Stat({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="rounded-[10px] bg-surface-2/50 px-2 py-2">
      <p className="text-[11px] text-muted">{label}</p>
      <div className="num mt-0.5 text-sm font-semibold">{value}</div>
    </div>
  );
}

// ---------------------------------------------------------------- one child
const TABS = [
  { id: "attendance", label: "Attendance", icon: ClipboardCheck },
  { id: "fees", label: "Fees", icon: Wallet },
  { id: "results", label: "Results", icon: GraduationCap },
  { id: "homework", label: "Homework", icon: NotebookPen },
  { id: "timetable", label: "Timetable", icon: Table2 },
  { id: "more", label: "Transport & library", icon: Bus },
] as const;

function ChildPage() {
  const { id } = useParams();
  const { t } = useI18n();
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") ?? "attendance";
  const portal = usePortal();
  const idx = portal.data?.children.findIndex((c) => String(c.id) === id) ?? -1;
  const child = idx >= 0 ? portal.data!.children[idx] : undefined;
  if (portal.isLoading) return <Skeleton className="h-40" />;
  if (!child) return <Empty title={t("Not found")} action={<Link to="/"><Button variant="outline"><Home /> {t("Home")}</Button></Link>} />;
  const cur = portal.data!.school.currency;
  return (
    <>
      <Link to="/" className="mb-3 inline-flex items-center gap-1 text-sm text-muted hover:text-text"><ChevronLeft className="size-4 rtl:rotate-180" /> {t("All children")}</Link>
      <div className="animate-rise mb-4 flex items-center gap-3">
        <Avatar child={child} size="size-14" i={idx} />
        <div className="min-w-0">
          <h1 className="truncate text-[22px] font-bold leading-tight">{child.name}</h1>
          <p className="truncate text-sm text-muted">{child.class_name ?? "—"}{child.roll_no ? ` · ${t("Roll")} ${child.roll_no}` : ""} · {child.admission_no}</p>
        </div>
      </div>
      <div role="tablist" className="-mx-3 mb-4 flex gap-1.5 overflow-x-auto px-3 pb-1 [scrollbar-width:none]">
        {TABS.map((x) => (
          <button key={x.id} role="tab" aria-selected={tab === x.id} data-state={tab === x.id ? "active" : "inactive"}
            onClick={() => setParams({ tab: x.id }, { replace: true })}
            className={cn("flex shrink-0 items-center gap-1.5 rounded-full px-3.5 py-2 text-sm transition-colors",
              tab === x.id ? "bg-primary font-semibold text-white shadow-[0_6px_16px_-6px_var(--primary)]" : "bg-surface-2/70 text-muted hover:text-text")}>
            <x.icon className="size-4" /> {t(x.label)}
          </button>
        ))}
      </div>
      <div key={tab} className="animate-rise">
        {tab === "attendance" && <AttendanceTab id={child.id} />}
        {tab === "fees" && <FeesTab id={child.id} currency={cur} />}
        {tab === "results" && <ResultsTab child={child} />}
        {tab === "homework" && <HomeworkTab id={child.id} />}
        {tab === "timetable" && <TimetableTab id={child.id} />}
        {tab === "more" && <MoreTab id={child.id} currency={cur} />}
      </div>
    </>
  );
}

function Loading() {
  return <div className="grid gap-3"><Skeleton className="h-24" /><Skeleton className="h-48" /></div>;
}

// ---------------------------------------------------------------- attendance
function AttendanceTab({ id }: { id: number }) {
  const { t } = useI18n();
  const [month, setMonth] = useState(() => iso(new Date()).slice(0, 7));
  const q = useQuery({ queryKey: ["portal", id, "attendance", month], queryFn: () => api<any>(`/portal/children/${id}/attendance?month=${month}`) });
  const shift = (n: number) => {
    const [y, m] = month.split("-").map(Number);
    const d = new Date(y, m - 1 + n, 1);
    setMonth(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`);
  };
  const cells = useMemo(() => {
    const [y, m] = month.split("-").map(Number);
    const first = new Date(y, m - 1, 1);
    const days = new Date(y, m, 0).getDate();
    const lead = (first.getDay() + 6) % 7; // Monday first
    const marks: Record<string, string> = {};
    for (const d of q.data?.days ?? []) marks[d.date] = d.status;
    const holidays = new Set<string>();
    for (const h of q.data?.holidays ?? []) {
      for (let d = parse(h.start_date); d <= parse(h.end_date); d.setDate(d.getDate() + 1)) holidays.add(iso(d));
    }
    return [...Array(lead).fill(null), ...Array.from({ length: days }, (_, i) => {
      const iso = `${month}-${String(i + 1).padStart(2, "0")}`;
      return { day: i + 1, iso, status: marks[iso] ?? (holidays.has(iso) ? "holiday" : null), sunday: new Date(y, m - 1, i + 1).getDay() === 0 };
    })];
  }, [month, q.data]);
  const isCurrent = month >= iso(new Date()).slice(0, 7);
  return (
    <div className="grid gap-3">
      <Card><CardContent className="pt-4">
        <div className="mb-3 flex items-center justify-between">
          <Button variant="ghost" size="icon-sm" onClick={() => shift(-1)} aria-label="Previous month"><ChevronLeft className="rtl:rotate-180" /></Button>
          <p className="font-semibold">{fd(`${month}-01`, "month")}</p>
          <Button variant="ghost" size="icon-sm" onClick={() => shift(1)} disabled={isCurrent} aria-label="Next month"><ChevronRight className="rtl:rotate-180" /></Button>
        </div>
        <div className="grid grid-cols-7 gap-1 text-center text-[11px] text-muted">
          {["M", "T", "W", "T", "F", "S", "S"].map((d, i) => <span key={i}>{d}</span>)}
        </div>
        <div className="mt-1 grid grid-cols-7 gap-1">
          {cells.map((c, i) => c === null ? <span key={i} /> : (
            <div key={i} title={c.status ? t(STATUS[c.status]?.label ?? c.status) : undefined}
              className={cn("num grid aspect-square place-items-center rounded-[10px] text-sm transition-transform hover:scale-105", c.sunday && !c.status && "text-muted/60",
                !c.status && "bg-surface-2/40")}
              style={c.status ? { background: `color-mix(in oklab, ${STATUS[c.status]?.dot} 22%, transparent)`, color: STATUS[c.status]?.dot, fontWeight: 600 } : undefined}>
              {c.day}
            </div>
          ))}
        </div>
        <div className="mt-3 flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted">
          {Object.entries(STATUS).map(([k, s]) => <span key={k} className="flex items-center gap-1"><span className="size-2.5 rounded-full" style={{ background: s.dot }} />{t(s.label)}</span>)}
        </div>
      </CardContent></Card>
      {q.isLoading ? <Loading /> : q.data && (
        <div className="grid grid-cols-2 gap-3">
          <Card className="p-4">
            <p className="text-xs text-muted">{t("This month")}</p>
            <p className="num text-2xl font-bold">{q.data.summary.percentage == null ? "—" : `${q.data.summary.percentage}%`}</p>
            <p className="text-xs text-muted">{Object.entries(q.data.summary.counts).map(([k, n]) => `${t(STATUS[k]?.label ?? k)} ${n}`).join(" · ") || t("No days marked yet")}</p>
          </Card>
          <Card className="p-4">
            <p className="text-xs text-muted">{t("This session")}</p>
            <p className="num text-2xl font-bold">{q.data.session?.percentage == null ? "—" : `${q.data.session.percentage}%`}</p>
            <p className="text-xs text-muted">{q.data.session ? `${q.data.session.marked} ${t("days marked")}` : ""}</p>
          </Card>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- fees
function FeesTab({ id, currency }: { id: number; currency: string }) {
  const { t } = useI18n();
  const q = useQuery({ queryKey: ["portal", id, "fees"], queryFn: () => api<any>(`/portal/children/${id}/fees`) });
  if (q.isLoading) return <Loading />;
  if (!q.data) return null;
  const due = Number(q.data.total_due);
  return (
    <div className="grid gap-3">
      <Card className="p-4">
        <p className="text-xs text-muted">{t("Total due")}</p>
        <p className={cn("num text-3xl font-bold", due > 0 ? "text-red-600 dark:text-red-400" : "text-green-600 dark:text-green-400")}>{money(q.data.total_due, currency)}</p>
        {due > 0 && q.data.next_due_date && <p className="text-xs text-muted">{t("Due by")} {fmtDate(q.data.next_due_date)}</p>}
        {due <= 0 && <p className="text-xs text-muted">{t("All fees are paid. Thank you!")}</p>}
      </Card>
      <h3 className="mt-1 text-sm font-semibold">{t("Vouchers")}</h3>
      {q.data.invoices.length === 0 && <p className="text-sm text-muted">{t("No vouchers yet.")}</p>}
      {q.data.invoices.map((inv: any) => (
        <Card key={inv.id} className="p-4">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="font-semibold">{inv.kind === "monthly" ? fd(`${inv.period}-01`, "month") : inv.items[0]?.description ?? inv.kind}</p>
              <p className="num text-xs text-muted">{inv.invoice_no} · {t("Due")} {fmtDate(inv.due_date)}</p>
            </div>
            <Badge tone={inv.status === "paid" ? "success" : inv.overdue ? "danger" : inv.status === "partial" ? "warning" : "neutral"}>
              {t(inv.status === "paid" ? "Paid" : inv.overdue ? "Overdue" : inv.status === "partial" ? "Partly paid" : "Unpaid")}
            </Badge>
          </div>
          <ul className="mt-2 space-y-0.5 text-xs text-muted">
            {inv.items.map((it: any, i: number) => <li key={i} className="flex justify-between"><span>{it.description}</span><span className="num">{money(it.amount, currency)}</span></li>)}
          </ul>
          <div className="mt-2 flex items-center justify-between border-t border-[var(--hairline)] pt-2 text-sm">
            <span className="num">{t("Total")} <b>{money(inv.net_amount, currency)}</b>{Number(inv.paid_amount) > 0 && <span className="text-muted"> · {t("Paid")} {money(inv.paid_amount, currency)}</span>}</span>
            <Button size="sm" variant="outline" onClick={() => download(`/portal/children/${id}/fees/${inv.id}/voucher.pdf`, `voucher-${inv.invoice_no}.pdf`)}><Download /> {t("Voucher")}</Button>
          </div>
        </Card>
      ))}
      {q.data.payments.length > 0 && <>
        <h3 className="mt-1 text-sm font-semibold">{t("Payments")}</h3>
        <Card><CardContent className="pt-2">
          <ul className="divide-y divide-[var(--hairline)]">
            {q.data.payments.map((p: any) => (
              <li key={p.id} className="flex items-center gap-3 py-2.5 text-sm">
                <span className="num w-24 shrink-0 text-xs text-muted">{fmtDate(p.paid_on)}</span>
                <span className="num min-w-0 flex-1 font-medium">{money(p.amount, currency)} <span className="text-xs font-normal text-muted">· {p.method}</span></span>
                <Button size="sm" variant="ghost" onClick={() => download(`/portal/children/${id}/fees/receipts/${p.id}.pdf`, `receipt-${p.receipt_no}.pdf`)} aria-label={t("Receipt")}><FileText /></Button>
              </li>
            ))}
          </ul>
        </CardContent></Card>
      </>}
    </div>
  );
}

// ---------------------------------------------------------------- results
function ResultsTab({ child }: { child: Child }) {
  const { t } = useI18n();
  const q = useQuery({ queryKey: ["portal", child.id, "results"], queryFn: () => api<any[]>(`/portal/children/${child.id}/results`) });
  if (q.isLoading) return <Loading />;
  if (!q.data?.length) return <Card><CardContent className="pt-5"><Empty icon={<GraduationCap />} title={t("No results yet")} hint={t("Results appear here once the school publishes them.")} /></CardContent></Card>;
  return (
    <div className="grid gap-3">
      {q.data.map((r) => (
        <Card key={r.exam_id} className="p-4">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="font-semibold">{r.exam}</p>
              <p className="text-xs text-muted">{r.session} · {fmtDate(r.end_date)}</p>
            </div>
            <div className="text-end">
              <p className="num text-2xl font-bold leading-none">{r.percentage}%</p>
              <Badge tone={r.result === "pass" ? "success" : "danger"} className="mt-1">{r.grade} · {t(r.result === "pass" ? "Pass" : "Fail")}</Badge>
            </div>
          </div>
          <p className="num mt-2 text-xs text-muted">
            {t("Marks")} {r.total_obtained} / {r.total_max}
            {r.section_position && ` · ${t("Position in section")} ${r.section_position}`}
            {r.class_position && ` · ${t("in class")} ${r.class_position}`}
          </p>
          <div className="mt-3 grid gap-1.5">
            {r.subjects.map((s: any, i: number) => (
              <div key={i} className="flex items-center gap-2 text-sm">
                <span className="min-w-0 flex-1 truncate">{s.subject}</span>
                <div className="h-2 w-24 overflow-hidden rounded-full bg-surface-2">
                  <div className={cn("h-full rounded-full transition-[width] duration-700", s.passed ? "bg-primary" : "bg-red-500")} style={{ width: `${Math.min(100, Number(s.percentage ?? 0))}%` }} />
                </div>
                <span className="num w-12 text-end text-xs">{s.is_absent ? t("Absent") : `${s.percentage}%`}</span>
                <span className={cn("num w-8 text-end text-xs font-semibold", !s.passed && "text-red-600")}>{s.grade}</span>
              </div>
            ))}
          </div>
          <div className="mt-3 flex justify-end">
            <Button size="sm" variant="outline" onClick={() => download(`/portal/children/${child.id}/results/${r.exam_id}/report-card.pdf`, `report-card-${child.admission_no}-${r.exam_id}.pdf`)}>
              <Download /> {t("Report card")}
            </Button>
          </div>
        </Card>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------- homework
function HomeworkTab({ id }: { id: number }) {
  const { t } = useI18n();
  const [days, setDays] = useState(14);
  const q = useQuery({ queryKey: ["portal", id, "homework", days], queryFn: () => api<any[]>(`/portal/children/${id}/homework?days=${days}`) });
  const groups = useMemo(() => {
    const m = new Map<string, any[]>();
    for (const h of q.data ?? []) m.set(h.assigned_on, [...(m.get(h.assigned_on) ?? []), h]);
    return [...m.entries()];
  }, [q.data]);
  if (q.isLoading) return <Loading />;
  if (!groups.length) return <Card><CardContent className="pt-5"><Empty icon={<NotebookPen />} title={t("No homework in the last two weeks")} /></CardContent></Card>;
  return (
    <div className="grid gap-4">
      {groups.map(([day, items]) => (
        <div key={day}>
          <p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">{fd(day, "dayMonth")}</p>
          <div className="grid gap-2">
            {items.map((h) => (
              <Card key={h.id} className="p-4">
                <div className="flex items-start justify-between gap-2">
                  <p className="font-semibold">{h.subject && <span className="text-primary">{h.subject}: </span>}{h.title}</p>
                  {h.kind !== "homework" && <Badge tone="info">{h.kind.replace(/_/g, " ")}</Badge>}
                </div>
                <p dir={h.language === "ur" ? "rtl" : undefined} className={cn("mt-1 whitespace-pre-line text-sm", h.language === "ur" && "font-[var(--font-urdu)] text-base leading-8")}>{h.details}</p>
                <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted">
                  {h.due_date && <span>{t("Due")} {fmtDate(h.due_date)}</span>}
                  {h.teacher && <span>· {h.teacher}</span>}
                  {h.submission && <Badge tone={h.submission === "submitted" || h.submission === "checked" ? "success" : h.submission === "not_submitted" ? "danger" : "warning"}>{h.submission.replace(/_/g, " ")}</Badge>}
                </div>
                {h.attachments.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-2">
                    {h.attachments.map((a: any) => (
                      <Button key={a.id} size="sm" variant="outline" onClick={() => download(`/portal/children/${id}/homework/attachments/${a.id}`, a.name)}><Paperclip /> {a.name}</Button>
                    ))}
                  </div>
                )}
              </Card>
            ))}
          </div>
        </div>
      ))}
      {days < 120 && <Button variant="ghost" onClick={() => setDays(days < 60 ? 60 : 120)}>{t("Show older")}</Button>}
    </div>
  );
}

// ---------------------------------------------------------------- timetable
function TimetableTab({ id }: { id: number }) {
  const { t } = useI18n();
  const today = (new Date().getDay() + 6) % 7;
  const [day, setDay] = useState(today > 5 ? 0 : today);
  const q = useQuery({ queryKey: ["portal", id, "timetable"], queryFn: () => api<any>(`/portal/children/${id}/timetable`) });
  if (q.isLoading) return <Loading />;
  if (!q.data?.entries.length) return <Card><CardContent className="pt-5"><Empty icon={<Table2 />} title={t("No timetable published yet")} /></CardContent></Card>;
  const names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const slot = (pid: number) => q.data.entries.find((e: any) => e.weekday === day && e.period_id === pid);
  return (
    <div className="grid gap-3">
      <div role="tablist" className="grid grid-cols-6 gap-1">
        {names.map((n, i) => (
          <button key={n} role="tab" data-state={day === i ? "active" : "inactive"} onClick={() => setDay(i)}
            className={cn("rounded-[10px] py-2 text-sm", day === i ? "bg-primary font-semibold text-white" : "bg-surface-2/70 text-muted")}>{t(n)}</button>
        ))}
      </div>
      <Card><CardContent className="pt-2">
        <ul className="divide-y divide-[var(--hairline)]">
          {q.data.periods.map((p: any) => {
            const e = slot(p.id);
            return (
              <li key={p.id} className={cn("flex items-center gap-3 py-2.5 text-sm", p.kind !== "period" && "text-muted")}>
                <span className="num w-24 shrink-0 text-xs text-muted">{p.start_time}–{p.end_time}</span>
                <span className="min-w-0 flex-1">
                  {p.kind !== "period" ? <i>{p.label}</i> : e ? <><b>{e.subject}</b>{e.teacher && <span className="text-xs text-muted"> · {e.teacher}</span>}</> : <span className="text-muted">—</span>}
                </span>
              </li>
            );
          })}
        </ul>
      </CardContent></Card>
    </div>
  );
}

// ---------------------------------------------------------------- transport & library
function MoreTab({ id, currency }: { id: number; currency: string }) {
  const { t } = useI18n();
  const tr = useQuery({ queryKey: ["portal", id, "transport"], queryFn: () => api<any>(`/portal/children/${id}/transport`) });
  const lib = useQuery({ queryKey: ["portal", id, "library"], queryFn: () => api<any[]>(`/portal/children/${id}/library`) });
  return (
    <div className="grid gap-3">
      <Card className="p-4">
        <p className="mb-2 flex items-center gap-2 font-semibold"><Bus className="size-4 text-primary" /> {t("School transport")}</p>
        {tr.isLoading ? <Skeleton className="h-12" /> : !tr.data ? <p className="text-sm text-muted">{t("Not using school transport.")}</p> : (
          <dl className="grid grid-cols-2 gap-x-3 gap-y-2 text-sm">
            <Info label={t("Route")} value={tr.data.route} />
            <Info label={t("Stop")} value={tr.data.stop ?? "—"} />
            <Info label={t("Pick-up")} value={tr.data.pickup ? tr.data.pickup_time ?? "—" : t("No")} />
            <Info label={t("Drop-off")} value={tr.data.drop ? tr.data.drop_time ?? "—" : t("No")} />
            <Info label={t("Vehicle")} value={tr.data.vehicle ?? "—"} />
            <Info label={t("Monthly fee")} value={money(tr.data.monthly_fee, currency)} />
            {tr.data.driver_name && <Info label={t("Driver")} value={<>{tr.data.driver_name}{tr.data.driver_phone && <> · <a className="num text-primary" href={`tel:${tr.data.driver_phone}`}>{tr.data.driver_phone}</a></>}</>} />}
          </dl>
        )}
      </Card>
      <Card className="p-4">
        <p className="mb-2 flex items-center gap-2 font-semibold"><BookOpen className="size-4 text-primary" /> {t("Library books")}</p>
        {lib.isLoading ? <Skeleton className="h-12" /> : !lib.data?.length ? <p className="text-sm text-muted">{t("No library books borrowed.")}</p> : (
          <ul className="divide-y divide-[var(--hairline)]">
            {lib.data.map((b, i) => (
              <li key={i} className="flex items-center gap-3 py-2 text-sm">
                <span className="min-w-0 flex-1"><b>{b.title}</b>{b.author && <span className="text-xs text-muted"> · {b.author}</span>}</span>
                <Badge tone={b.overdue ? "danger" : "neutral"}>{t(b.overdue ? "Overdue" : "Return by")} {fd(b.due_date, "short")}</Badge>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

function Info({ label, value }: { label: string; value: ReactNode }) {
  return <div><dt className="text-xs text-muted">{label}</dt><dd className="font-medium">{value}</dd></div>;
}
