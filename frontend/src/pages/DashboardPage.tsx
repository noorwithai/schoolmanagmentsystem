import { useQuery } from "@tanstack/react-query";
import {
  AlertCircle,
  Banknote,
  CalendarDays,
  Cake,
  ClipboardCheck,
  GraduationCap,
  Layers,
  UserCheck,
  Users,
  Wallet,
} from "lucide-react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Badge, Card, CardContent, CardHeader, CardTitle, Empty, PageHeader, Skeleton, StatCard } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { fmtDate, money, titleCase } from "@/lib/utils";

type Dash = {
  session: { name: string };
  counts: { students: number; teachers: number; staff: number; classes: number; sections: number; new_admissions_this_month: number };
  attendance_today: { marked: number; present: number; absent: number; leave: number; late: number; half_day: number; not_marked: number; percentage: number | null; staff_present: number; staff_absent: number };
  finance: { month_collection?: string; today_collection?: string; pending_fees?: string; pending_vouchers?: number; billed_this_month?: string; revenue_series?: { month: string; collection: string }[]; total_income?: string; total_expenses?: string; net_balance?: string };
  class_distribution: { class_name: string; students: number }[];
  upcoming_events: { id: number; title: string; type: string; start_date: string; end_date: string; is_holiday: boolean }[];
  birthdays: { id: number; name: string; date: string; age: number; type: string }[];
  recent_admissions: { id: number; name: string; admission_no: string; admission_date: string }[];
  recent_activities: { at: string; user: string | null; summary: string | null; action: string }[];
};

const axis = { fontSize: 11, fill: "var(--muted)" };

function ChartTip({ active, payload, label, fmt }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-border bg-surface px-3 py-2 text-xs shadow-md">
      <p className="text-muted">{label}</p>
      <p className="num font-semibold">{fmt(payload[0].value)}</p>
    </div>
  );
}

export default function DashboardPage() {
  const { me } = useAuth();
  const { t } = useI18n();
  const { data: d, isLoading, error } = useQuery({ queryKey: ["dashboard"], queryFn: () => api<Dash>("/dashboard"), refetchInterval: 60_000 });
  const cur = me?.school.currency ?? "PKR";
  const fin = d?.finance ?? {};
  const hasFin = !!d && "month_collection" in fin;

  if (error) return <Empty icon={<AlertCircle />} title="Could not load the dashboard" hint={(error as Error).message} />;
  const att = d?.attendance_today;

  return (
    <>
      <PageHeader
        title={`${t("Dashboard")}`}
        subtitle={d ? `${me?.school.name} · Session ${d.session.name} · ${fmtDate(new Date(), me?.school.date_format)}` : undefined}
      />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard loading={isLoading} label={t("Total students")} value={d?.counts.students} icon={<GraduationCap />}
          hint={d && `${d.counts.new_admissions_this_month} ${t("New admissions").toLowerCase()} this month`} />
        <StatCard loading={isLoading} label={t("Teachers")} value={d?.counts.teachers} icon={<Users />} tone="info"
          hint={d && `${d.counts.staff} ${t("Support staff").toLowerCase()}`} />
        <StatCard loading={isLoading} label={t("Classes / sections")} value={d && `${d.counts.classes} / ${d.counts.sections}`} icon={<Layers />} tone="info" />
        <StatCard loading={isLoading} label={t("Today's attendance")} tone="success" icon={<ClipboardCheck />}
          value={att?.percentage != null ? `${att.percentage}%` : att ? "Not marked" : "—"}
          hint={att && `${att.present} ${t("Present").toLowerCase()} · ${att.absent} ${t("Absent").toLowerCase()} · ${att.not_marked} pending`} />
        {hasFin && (
          <>
            <StatCard loading={isLoading} label={t("Monthly collection")} value={money(fin.month_collection, cur)} icon={<Wallet />}
              hint={`Today: ${money(fin.today_collection, cur)}`} />
            <StatCard loading={isLoading} label={t("Pending fees")} value={money(fin.pending_fees, cur)} icon={<AlertCircle />} tone="warning"
              hint={`${fin.pending_vouchers} open vouchers`} />
            <StatCard loading={isLoading} label="Billed this month" value={money(fin.billed_this_month, cur)} icon={<Banknote />} tone="info" />
            <StatCard loading={isLoading} label={t("Net balance")} value={money(fin.net_balance, cur)} icon={<UserCheck />} tone="success"
              hint={`Income ${money(fin.total_income, cur)} · Expenses ${money(fin.total_expenses, cur)}`} />
          </>
        )}
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        {hasFin && (
          <Card className="xl:col-span-2">
            <CardHeader><CardTitle>{t("Fee collection (12 months)")}</CardTitle></CardHeader>
            <CardContent className="h-64">
              {isLoading ? <Skeleton className="h-full" /> : (
                <ResponsiveContainer>
                  <BarChart data={fin.revenue_series?.map((r) => ({ ...r, collection: Number(r.collection) }))} margin={{ left: 0, right: 8, top: 8 }} barCategoryGap="28%">
                    <CartesianGrid vertical={false} stroke="var(--border)" />
                    <XAxis dataKey="month" tick={axis} tickLine={false} axisLine={false}
                      tickFormatter={(m: string) => new Date(`${m}-01T00:00:00`).toLocaleString("en", { month: "short" })} />
                    <YAxis tick={axis} tickLine={false} axisLine={false} width={48}
                      tickFormatter={(v: number) => (v >= 1000 ? `${Math.round(v / 1000)}k` : String(v))} />
                    <Tooltip cursor={{ fill: "var(--surface-2)" }} content={<ChartTip fmt={(v: number) => money(v, cur)} />} />
                    <Bar dataKey="collection" fill="var(--primary)" radius={[4, 4, 0, 0]} maxBarSize={28} />
                  </BarChart>
                </ResponsiveContainer>
              )}
            </CardContent>
          </Card>
        )}
        <Card className={hasFin ? "" : "xl:col-span-2"}>
          <CardHeader>
            <CardTitle>{t("Today's attendance")}</CardTitle>
            <Link to="/attendance" className="text-xs text-primary hover:underline">Mark</Link>
          </CardHeader>
          <CardContent>
            {!att ? <Skeleton className="h-40" /> : (
              <>
                {att.marked > 0 && (
                  <div className="mb-4 flex h-2.5 gap-[2px] overflow-hidden rounded-full" aria-hidden>
                    {[["present", att.present - att.late, "bg-green-500"], ["late", att.late, "bg-amber-400"], ["leave", att.leave, "bg-sky-500"], ["absent", att.absent, "bg-red-500"]].map(([k, v, c]) =>
                      Number(v) > 0 ? <div key={k as string} className={c as string} style={{ flex: Number(v) }} /> : null)}
                  </div>
                )}
                <dl className="grid grid-cols-2 gap-3 text-sm">
                  {[["Present", att.present - att.late, "success"], ["Late", att.late, "warning"], ["Leave", att.leave, "info"], ["Absent", att.absent, "danger"]].map(([k, v, tone]) => (
                    <div key={k as string} className="rounded-lg border border-border p-3">
                      <dt className="flex items-center gap-1.5 text-xs text-muted"><Badge tone={tone as any}>{t(k as string)}</Badge></dt>
                      <dd className="num mt-1 text-xl font-semibold">{v as number}</dd>
                    </div>
                  ))}
                </dl>
                <p className="mt-3 text-xs text-muted">Staff today: {att.staff_present} present · {att.staff_absent} absent · Students not yet marked: {att.not_marked}</p>
              </>
            )}
          </CardContent>
        </Card>
        <Card className={hasFin ? "xl:col-span-2" : "xl:col-span-1"}>
          <CardHeader><CardTitle>{t("Class-wise students")}</CardTitle></CardHeader>
          <CardContent className="h-64">
            {isLoading ? <Skeleton className="h-full" /> : (
              <ResponsiveContainer>
                <BarChart data={d?.class_distribution} margin={{ left: 0, right: 8, top: 8 }} barCategoryGap="24%">
                  <CartesianGrid vertical={false} stroke="var(--border)" />
                  <XAxis dataKey="class_name" tick={axis} tickLine={false} axisLine={false} interval={0}
                    tickFormatter={(n: string) => n.replace("Class ", "C")} />
                  <YAxis tick={axis} tickLine={false} axisLine={false} width={32} allowDecimals={false} />
                  <Tooltip cursor={{ fill: "var(--surface-2)" }} content={<ChartTip fmt={(v: number) => `${v} students`} />} />
                  <Bar dataKey="students" fill="var(--primary)" radius={[4, 4, 0, 0]} maxBarSize={28} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{t("Upcoming events")}</CardTitle>
            <Link to="/calendar" className="text-xs text-primary hover:underline">Calendar</Link>
          </CardHeader>
          <CardContent>
            {d?.upcoming_events.length === 0 && <p className="text-sm text-muted">Nothing scheduled in the next 45 days.</p>}
            <ul className="space-y-2.5">
              {d?.upcoming_events.map((e) => (
                <li key={e.id} className="flex items-start gap-3">
                  <div className="num grid w-11 shrink-0 place-items-center rounded-lg bg-surface-2 py-1 text-center leading-tight">
                    <span className="text-[10px] uppercase text-muted">{new Date(`${e.start_date}T00:00:00`).toLocaleString("en", { month: "short" })}</span>
                    <span className="text-sm font-semibold">{e.start_date.slice(8)}</span>
                  </div>
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">{e.title}</p>
                    <p className="text-xs text-muted">{titleCase(e.type)}{e.is_holiday && " · holiday"}{e.end_date !== e.start_date && ` · until ${fmtDate(e.end_date)}`}</p>
                  </div>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card>
          <CardHeader><CardTitle>{t("New admissions")}</CardTitle></CardHeader>
          <CardContent>
            <ul className="divide-y divide-border">
              {d?.recent_admissions.map((s) => (
                <li key={s.id} className="flex items-center justify-between py-2 text-sm">
                  <Link to={`/students/${s.id}`} className="font-medium hover:text-primary">{s.name}</Link>
                  <span className="num text-xs text-muted">{s.admission_no}</span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle className="flex items-center gap-2"><Cake className="size-4 text-muted" /> {t("Birthdays")} · next 7 days</CardTitle></CardHeader>
          <CardContent>
            {d?.birthdays.length === 0 && <p className="text-sm text-muted">No birthdays this week.</p>}
            <ul className="divide-y divide-border">
              {d?.birthdays.map((b) => (
                <li key={`${b.type}${b.id}`} className="flex items-center justify-between py-2 text-sm">
                  <span>{b.name} <span className="text-xs text-muted">({b.type}, turns {b.age})</span></span>
                  <span className="num text-xs text-muted">{fmtDate(b.date).slice(0, 5)}</span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle className="flex items-center gap-2"><CalendarDays className="size-4 text-muted" /> {t("Recent activity")}</CardTitle></CardHeader>
          <CardContent>
            {d?.recent_activities.length === 0 && <p className="text-sm text-muted">No activity visible to your role.</p>}
            <ul className="space-y-2">
              {d?.recent_activities.map((a, i) => (
                <li key={i} className="text-sm">
                  <p className="line-clamp-1">{a.summary ?? titleCase(a.action)}</p>
                  <p className="text-xs text-muted">{a.user ?? "System"} · {new Date(a.at).toLocaleString()}</p>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </div>
    </>
  );
}
