import * as DM from "@radix-ui/react-dropdown-menu";
import { useQuery } from "@tanstack/react-query";
import {
  Bell,
  Building2,
  ChevronsLeft,
  KeyRound,
  Languages,
  LogOut,
  Menu,
  Moon,
  Search,
  Sun,
  UserRound,
} from "lucide-react";
import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { cn, initials } from "@/lib/utils";
import { useLicense } from "@/pages/LicensePage";
import { NAV } from "./nav";

function useTheme() {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));
  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    localStorage.setItem("sms.theme", dark ? "dark" : "light");
  }, [dark]);
  return { dark, toggle: () => setDark((d) => !d) };
}

function Menu_({ trigger, children, align = "end" }: { trigger: ReactNode; children: ReactNode; align?: "start" | "end" }) {
  return (
    <DM.Root>
      <DM.Trigger asChild>{trigger}</DM.Trigger>
      <DM.Portal>
        <DM.Content
          align={align}
          sideOffset={6}
          className="glass animate-pop z-50 min-w-56 rounded-2xl border p-1.5 text-sm shadow-[var(--shadow-3)]"
        >
          {children}
        </DM.Content>
      </DM.Portal>
    </DM.Root>
  );
}
/** iOS Settings-style tile colour for each sidebar group. */
const GROUP_TILE: Record<string, string> = {
  Overview: "#0a84ff", Academics: "#30b0c7", Examinations: "#af52de", Finance: "#34c759",
  Payroll: "#ff9f0a", Services: "#ff6482", People: "#5e5ce6", System: "#8e8e93",
};
const itemCls = "flex cursor-pointer items-center gap-2 rounded-lg px-2.5 py-2 outline-none data-[highlighted]:bg-surface-2 [&_svg]:size-4 [&_svg]:text-muted";

type SearchHit = { type: string; id: number; title: string; subtitle: string; link: string };

function GlobalSearch({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [active, setActive] = useState(0);
  const nav = useNavigate();
  const { t } = useI18n();
  useEffect(() => {
    const id = setTimeout(() => setDebounced(q.trim()), 200);
    return () => clearTimeout(id);
  }, [q]);
  const { data, isFetching } = useQuery({
    queryKey: ["search", debounced],
    queryFn: () => api<SearchHit[]>(`/search?q=${encodeURIComponent(debounced)}`),
    enabled: debounced.length >= 2,
  });
  const hits = data ?? [];
  const go = (h: SearchHit) => {
    onOpenChange(false);
    setQ("");
    nav(h.link);
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={t("Search")} size="md">
      <div className="relative">
        <Search className="absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted" />
        <input
          autoFocus
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setActive(0);
          }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") setActive((a) => Math.min(a + 1, hits.length - 1));
            if (e.key === "ArrowUp") setActive((a) => Math.max(a - 1, 0));
            if (e.key === "Enter" && hits[active]) go(hits[active]);
          }}
          placeholder={t("Search students, staff, vouchers…")}
          className="h-11 w-full rounded-xl border border-[var(--hairline)] bg-surface-2 ps-9 pe-3 text-sm shadow-[inset_0_1px_2px_rgba(0,0,0,0.05)] focus:border-primary focus:shadow-[0_0_0_4px_var(--ring)] focus:outline-none"
        />
      </div>
      <div className="mt-3 max-h-80 overflow-y-auto">
        {debounced.length >= 2 && !isFetching && hits.length === 0 && (
          <p className="py-6 text-center text-sm text-muted">No matches for “{debounced}”</p>
        )}
        {hits.map((h, i) => (
          <button
            key={`${h.type}-${h.id}`}
            onClick={() => go(h)}
            onMouseEnter={() => setActive(i)}
            className={cn("flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2 text-start", i === active && "bg-surface-2")}
          >
            <div className="min-w-0">
              <p className="truncate text-sm font-medium">{h.title}</p>
              <p className="truncate text-xs text-muted">{h.subtitle}</p>
            </div>
            <span className="rounded bg-surface-2 px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-muted">{h.type}</span>
          </button>
        ))}
      </div>
    </Dialog>
  );
}

type Alert = { id: string; title: string; body: string; link: string; level: string };

function Notifications() {
  const { t } = useI18n();
  const { data } = useQuery({ queryKey: ["notifications"], queryFn: () => api<Alert[]>("/notifications"), refetchInterval: 60_000 });
  const n = data?.length ?? 0;
  const nav = useNavigate();
  return (
    <Menu_
      trigger={
        <Button variant="ghost" size="icon" aria-label={t("Notifications")} className="relative">
          <Bell />
          {n > 0 && (
            <span className="num absolute end-1 top-1 grid min-w-4 place-items-center rounded-full bg-danger px-1 text-[10px] font-semibold text-white">
              {n}
            </span>
          )}
        </Button>
      }
    >
      <div className="px-2.5 py-2 text-xs font-semibold text-muted">{t("Notifications")}</div>
      {n === 0 && <p className="px-2.5 pb-3 text-sm text-muted">{t("No notifications")}</p>}
      {data?.map((a) => (
        <DM.Item key={a.id} className={cn(itemCls, "items-start")} onSelect={() => nav(a.link)}>
          <span
            className={cn(
              "mt-1.5 size-2 shrink-0 rounded-full",
              a.level === "danger" ? "bg-danger" : a.level === "warning" ? "bg-warning" : "bg-primary",
            )}
          />
          <span>
            <span className="block font-medium">{a.title}</span>
            <span className="block text-xs text-muted">{a.body}</span>
          </span>
        </DM.Item>
      ))}
    </Menu_>
  );
}

/** Reminder while a license nears its end, and a warning during the grace days after it. */
function LicenseBanner({ canRenew }: { canRenew: boolean }) {
  const { data } = useLicense();
  if (data?.required && data.trial && data.days_left != null && data.state !== "expired") {
    const d = data.days_left;
    return (
      <div role="status" className="no-print flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-sky-500/30 bg-sky-500/12 px-4 py-2 text-sm text-sky-800 sm:px-7 dark:text-sky-300">
        <KeyRound className="size-4 shrink-0" />
        <span>
          Trial version: {d === 1 ? "last day today" : `${d} days left`}. Everything you enter is kept when you buy a license.{" "}
          {canRenew ? "" : "Please tell the administrator."}
        </span>
        {canRenew && (
          <Link to="/license" className="ms-auto font-semibold underline-offset-4 hover:underline">
            Enter license key
          </Link>
        )}
      </div>
    );
  }
  if (data?.required && data.state === "expired") {
    return (
      <div role="alert" className="no-print flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-red-500/30 bg-red-500/12 px-4 py-2 text-sm text-red-700 sm:px-7 dark:text-red-300">
        <KeyRound className="size-4 shrink-0" />
        <span>
          <b>Read-only.</b> The {data.trial ? "trial" : "license"} has ended: you can look at and print records, but nothing new is saved.{" "}
          {canRenew ? "Enter a license key from your supplier to continue working." : "Please tell the administrator."}
        </span>
        {canRenew && (
          <Link to="/license" className="ms-auto font-semibold underline-offset-4 hover:underline">
            Enter license key
          </Link>
        )}
      </div>
    );
  }
  if (!data?.required || (data.state !== "expiring" && data.state !== "grace") || data.days_left == null) return null;
  const grace = data.state === "grace";
  const stopIn = (data.grace_days ?? 7) + data.days_left;
  return (
    <div
      role="status"
      className={cn(
        "no-print flex flex-wrap items-center gap-x-3 gap-y-1 border-b px-4 py-2 text-sm sm:px-7",
        grace ? "border-red-500/30 bg-red-500/12 text-red-700 dark:text-red-300" : "border-amber-500/30 bg-amber-500/12 text-amber-800 dark:text-amber-300",
      )}
    >
      <KeyRound className="size-4 shrink-0" />
      <span>
        {grace
          ? `The license has ended. In ${stopIn} day${stopIn === 1 ? "" : "s"} the system becomes read-only (nothing new can be saved) unless it is renewed.`
          : data.days_left === 0
            ? "The license ends today."
            : `The license ends in ${data.days_left} day${data.days_left === 1 ? "" : "s"}.`}{" "}
        {canRenew ? "Get a renewal key from your supplier." : "Please tell the administrator."}
      </span>
      {canRenew && (
        <Link to="/license" className="ms-auto font-semibold underline-offset-4 hover:underline">
          Enter renewal key
        </Link>
      )}
    </div>
  );
}

export function AppShell() {
  const { me, logout, can, switchCampus } = useAuth();
  const { t, lang, setLang } = useI18n();
  const theme = useTheme();
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("sms.sidebar") === "collapsed");
  const [mobileOpen, setMobileOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const nav = useNavigate();
  const loc = useLocation();
  const seq = useRef<string>("");

  useEffect(() => localStorage.setItem("sms.sidebar", collapsed ? "collapsed" : "open"), [collapsed]);
  useEffect(() => setMobileOpen(false), [loc.pathname]);

  // Keyboard shortcuts: Ctrl/Cmd+K search, "g d" dashboard, "g s" students, …
  useEffect(() => {
    const shortcuts = Object.fromEntries(NAV.flatMap((g) => g.items).filter((i) => i.shortcut).map((i) => [i.shortcut!, i.to]));
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen(true);
        return;
      }
      const tag = (e.target as HTMLElement)?.tagName;
      if (["INPUT", "TEXTAREA", "SELECT"].includes(tag) || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "/") {
        e.preventDefault();
        setSearchOpen(true);
        return;
      }
      seq.current = (seq.current + " " + e.key).trim().split(" ").slice(-2).join(" ");
      const to = shortcuts[seq.current];
      if (to) {
        nav(to);
        seq.current = "";
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [nav]);

  if (!me) return null;
  const groups = NAV.map((g) => ({ ...g, items: g.items.filter((i) => !i.perm || i.perm.split("|").some((x) => can(x))) })).filter((g) => g.items.length);

  const sidebar = (
    <nav aria-label="Main" className="flex h-full flex-col">
      <div className={cn("flex h-16 items-center gap-2.5 px-4", collapsed && "lg:justify-center lg:px-0")}>
        <img src="/favicon.svg" alt="" className="size-9 shrink-0 rounded-[10px] shadow-[0_4px_10px_-2px_rgba(0,0,0,0.25)]" />
        <div className={cn("min-w-0", collapsed && "lg:hidden")}>
          <p className="truncate text-sm font-semibold leading-tight">
            {lang === "ur" && me.school.name_ur ? me.school.name_ur : me.school.name}
          </p>
          <p className="truncate text-[11px] text-muted">{me.campus.name}</p>
        </div>
      </div>
      <div data-glide className="flex-1 space-y-4 overflow-y-auto px-2.5 pb-3">
        {groups.map((g) => (
          <div key={g.label}>
            <p className={cn("mb-1 px-2.5 text-[11px] font-semibold uppercase tracking-wider text-muted/70", collapsed && "lg:hidden")}>{g.label}</p>
            <ul className="space-y-0.5">
              {g.items.map((i) => (
                <li key={i.to}>
                  <NavLink
                    to={i.to}
                    end={i.to === "/" || i.to === "/students" || i.to === "/staff"}
                    title={collapsed ? t(i.label) : undefined}
                    className={({ isActive }) =>
                      cn(
                        // hover highlight: a pill that slides between items (lib/glide.ts, index.css "sidebar hover")
                        "nav-item flex items-center gap-2.5 rounded-[10px] px-2 py-1.5 text-sm text-text/80 transition-colors hover:text-text",
                        // the raised pill behind the active item is drawn by [data-glide] above and slides between items
                        isActive && "font-semibold text-text",
                        collapsed && "lg:justify-center lg:px-0",
                      )
                    }
                  >
                    <span className="icon-tile grid size-[26px] shrink-0 place-items-center rounded-[7px]" style={{ "--tile": GROUP_TILE[g.label] ?? "var(--primary)" } as CSSProperties}>
                      <i.icon className="relative z-10 size-[15px]" strokeWidth={2.2} />
                    </span>
                    <span className={cn("truncate", collapsed && "lg:hidden")}>{t(i.label)}</span>
                  </NavLink>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      <button
        onClick={() => setCollapsed((c) => !c)}
        className="sidebar-collapse hidden items-center gap-2 border-t border-[var(--hairline)] px-4 py-3 text-xs text-muted transition-colors hover:text-text lg:flex"
        aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
      >
        <ChevronsLeft className={cn("size-4 transition-transform rtl:rotate-180", collapsed && "rotate-180 rtl:rotate-0")} />
        {!collapsed && "Collapse"}
      </button>
    </nav>
  );

  return (
    <div className="flex h-full">
      <aside
        className={cn(
          "glass no-print relative z-20 hidden shrink-0 border-e transition-[width] duration-200 lg:block",
          collapsed ? "w-[68px]" : "w-64",
        )}
      >
        {sidebar}
      </aside>
      {mobileOpen && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="animate-fade absolute inset-0 bg-black/30 backdrop-blur-sm" onClick={() => setMobileOpen(false)} />
          <aside className="glass absolute inset-y-0 start-0 w-64 border-e shadow-[var(--shadow-3)]">{sidebar}</aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col overflow-y-auto">
        {/* frosted bar: the page scrolls underneath it */}
        <header className="glass no-print sticky top-0 z-30 flex h-16 shrink-0 items-center gap-2 border-b px-3 sm:px-6">
          <Button variant="ghost" size="icon" className="lg:hidden" onClick={() => setMobileOpen(true)} aria-label="Open menu">
            <Menu />
          </Button>
          <button
            onClick={() => setSearchOpen(true)}
            className="flex h-9 w-full max-w-sm items-center gap-2 rounded-[10px] bg-[color-mix(in_oklab,var(--text)_6%,transparent)] px-3 text-sm text-muted shadow-[inset_0_1px_2px_rgba(0,0,0,0.05)] transition-colors hover:bg-[color-mix(in_oklab,var(--text)_9%,transparent)]"
          >
            <Search className="size-4" />
            <span className="truncate">{t("Search students, staff, vouchers…")}</span>
            <kbd className="ms-auto hidden rounded-md bg-surface px-1.5 py-0.5 text-[10px] font-medium shadow-[var(--shadow-1)] sm:inline">Ctrl K</kbd>
          </button>
          <div className="ms-auto flex items-center gap-1">
            {me.campuses.length > 1 && (
              <Menu_
                trigger={
                  <Button variant="ghost" size="sm" className="hidden sm:inline-flex">
                    <Building2 /> {me.campus.code}
                  </Button>
                }
              >
                {me.campuses.map((c) => (
                  <DM.Item key={c.id} className={itemCls} onSelect={() => switchCampus(c.id).then(() => nav("/"))}>
                    <Building2 /> {c.name} {c.id === me.campus.id && <span className="ms-auto text-xs text-primary">●</span>}
                  </DM.Item>
                ))}
              </Menu_>
            )}
            <Button variant="ghost" size="icon" onClick={() => setLang(lang === "en" ? "ur" : "en")} aria-label="Switch language" title={lang === "en" ? "اردو" : "English"}>
              <Languages />
            </Button>
            <Button variant="ghost" size="icon" onClick={theme.toggle} aria-label="Toggle dark mode">
              {theme.dark ? <Sun /> : <Moon />}
            </Button>
            <Notifications />
            <Menu_
              trigger={
                <button className="icon-tile ms-1 grid size-9 place-items-center rounded-full text-xs font-semibold" style={{ "--tile": "var(--primary)" } as CSSProperties} aria-label="Account menu">
                  {initials(me.full_name)}
                </button>
              }
            >
              <div className="px-2.5 py-2">
                <p className="text-sm font-medium">{me.full_name}</p>
                <p className="text-xs text-muted">{me.roles.map((r) => r.replace(/_/g, " ")).join(", ")}</p>
              </div>
              <DM.Separator className="my-1 h-px bg-border" />
              <DM.Item className={itemCls} asChild>
                <Link to="/account">
                  <UserRound /> My account
                </Link>
              </DM.Item>
              {can("settings.view") && (
                <DM.Item className={itemCls} asChild>
                  <Link to="/license">
                    <KeyRound /> License
                  </Link>
                </DM.Item>
              )}
              <DM.Item className={cn(itemCls, "text-danger [&_svg]:text-danger")} onSelect={() => logout().then(() => nav("/login"))}>
                <LogOut /> {t("Sign out")}
              </DM.Item>
            </Menu_>
          </div>
        </header>
        <LicenseBanner canRenew={can("settings.edit")} />
        <main className="min-w-0 flex-1">
          <div className="mx-auto max-w-[1400px] p-4 sm:p-7">
            <Outlet />
          </div>
        </main>
      </div>
      <GlobalSearch open={searchOpen} onOpenChange={setSearchOpen} />
    </div>
  );
}
