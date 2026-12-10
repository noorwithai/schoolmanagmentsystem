import * as React from "react";
import { cn } from "@/lib/utils";

/** A lifted surface that tilts in 3D toward the pointer. Pass `tilt={false}` for a still card. */
export function Card({ className, tilt = true, onPointerMove, onPointerLeave, ...p }: React.HTMLAttributes<HTMLDivElement> & { tilt?: boolean }) {
  const t = useTilt<HTMLDivElement>();
  if (!tilt) return <div className={cn("surface-3d", className)} onPointerMove={onPointerMove} onPointerLeave={onPointerLeave} {...p} />;
  return (
    <div
      ref={t.ref}
      className={cn("surface-3d tilt relative", className)}
      onPointerMove={(e) => { t.onPointerMove(e); onPointerMove?.(e); }}
      onPointerLeave={(e) => { t.onPointerLeave(); onPointerLeave?.(e); }}
      {...p}
    />
  );
}
export function CardHeader({ className, ...p }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("flex items-center justify-between gap-3 px-5 pt-4 pb-2", className)} {...p} />;
}
export function CardTitle({ className, ...p }: React.HTMLAttributes<HTMLHeadingElement>) {
  return <h3 className={cn("text-sm font-semibold text-text", className)} {...p} />;
}
export function CardContent({ className, ...p }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("px-5 pb-5", className)} {...p} />;
}

const field =
  "ui-field w-full rounded-[10px] border border-[var(--hairline)] bg-surface px-3 text-sm text-text shadow-[inset_0_1px_2px_rgba(16,24,40,0.05)] placeholder:text-muted/70 transition-[border-color,box-shadow] focus:border-primary focus:outline-none focus:shadow-[0_0_0_4px_var(--ring)] disabled:opacity-60 aria-[invalid=true]:border-danger dark:bg-surface-2 dark:shadow-[inset_0_1px_2px_rgba(0,0,0,0.35)]";

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  ({ className, ...p }, ref) => <input ref={ref} className={cn(field, "h-9", className)} {...p} />,
);
Input.displayName = "Input";

export const Select = React.forwardRef<HTMLSelectElement, React.SelectHTMLAttributes<HTMLSelectElement>>(
  ({ className, ...p }, ref) => <select ref={ref} className={cn(field, "h-9 pe-8", className)} {...p} />,
);
Select.displayName = "Select";

export const Textarea = React.forwardRef<HTMLTextAreaElement, React.TextareaHTMLAttributes<HTMLTextAreaElement>>(
  ({ className, ...p }, ref) => <textarea ref={ref} className={cn(field, "py-2 min-h-20", className)} {...p} />,
);
Textarea.displayName = "Textarea";

export function Label({ className, ...p }: React.LabelHTMLAttributes<HTMLLabelElement>) {
  return <label className={cn("text-xs font-medium text-muted", className)} {...p} />;
}

export function Field({
  label,
  required,
  error,
  hint,
  children,
  className,
}: {
  label: string;
  required?: boolean;
  error?: string;
  hint?: string;
  children: React.ReactNode;
  className?: string;
}) {
  // Tie the label (and hint/error) to a single form control child so screen readers announce them.
  const auto = React.useId();
  const only = React.isValidElement<{ id?: string; "aria-describedby"?: string }>(children) ? children : null;
  const id = only?.props.id ?? auto;
  const noteId = `${id}-note`;
  const note = error || hint;
  return (
    <div className={cn("flex flex-col gap-1.5", className)}>
      <Label htmlFor={only ? id : undefined}>
        {label}
        {required && <span className="text-danger"> *</span>}
      </Label>
      {only ? React.cloneElement(only, { id, "aria-describedby": note ? noteId : only.props["aria-describedby"] }) : children}
      {error ? <p id={noteId} className="text-xs text-danger">{error}</p> : hint ? <p id={noteId} className="text-xs text-muted">{hint}</p> : null}
    </div>
  );
}

const badgeTones = {
  neutral: "bg-surface-2 text-muted",
  primary: "bg-primary-soft text-primary",
  success: "bg-green-500/12 text-green-700 dark:text-green-400",
  warning: "bg-amber-500/15 text-amber-700 dark:text-amber-400",
  danger: "bg-red-500/12 text-red-700 dark:text-red-400",
  info: "bg-sky-500/12 text-sky-700 dark:text-sky-400",
};
export function Badge({
  tone = "neutral",
  className,
  ...p
}: React.HTMLAttributes<HTMLSpanElement> & { tone?: keyof typeof badgeTones }) {
  return (
    <span
      className={cn("ui-badge inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium", badgeTones[tone], className)}
      {...p}
    />
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("skeleton h-4", className)} aria-hidden />;
}

export function Empty({ icon, title, hint, action }: { icon?: React.ReactNode; title: string; hint?: string; action?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 py-12 text-center">
      {icon && <div className="empty-float mb-1 text-muted [&_svg]:size-8">{icon}</div>}
      <p className="font-medium">{title}</p>
      {hint && <p className="max-w-sm text-sm text-muted">{hint}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: React.ReactNode }) {
  return (
    <div className="animate-rise mb-6 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-[28px] font-bold leading-tight tracking-[-0.022em]">{title}</h1>
        {subtitle && <p className="mt-0.5 text-sm text-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2 no-print">{actions}</div>}
    </div>
  );
}

const EDITING = "input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]), textarea, select, [contenteditable=true]";

/**
 * Pointer-driven 3D tilt with a glare highlight (off for touch and reduced-motion users).
 * Without `max` the angle follows the card's size: about 6° for a stat card, 1.5° for a full-width
 * panel, so big forms and charts only lean slightly. The card holds still while someone types in it.
 */
export function useTilt<T extends HTMLElement>(max?: number) {
  const ref = React.useRef<T>(null);
  const still = React.useMemo(
    () => typeof window !== "undefined" && (window.matchMedia("(prefers-reduced-motion: reduce)").matches || window.matchMedia("(hover: none)").matches),
    [],
  );
  const onPointerMove = (e: React.PointerEvent<T>) => {
    const el = ref.current;
    if (!el || still || e.pointerType === "touch") return;
    const r = el.getBoundingClientRect();
    if (document.activeElement && el.contains(document.activeElement) && document.activeElement.matches(EDITING)) {
      onPointerLeave();
      return;
    }
    const deg = max ?? Math.min(7, Math.max(1.2, 1600 / Math.max(r.width, r.height)));
    const x = (e.clientX - r.left) / r.width;
    const y = (e.clientY - r.top) / r.height;
    el.style.setProperty("--ry", `${((x - 0.5) * 2 * deg).toFixed(2)}deg`);
    el.style.setProperty("--rx", `${((0.5 - y) * 2 * deg).toFixed(2)}deg`);
    el.style.setProperty("--mx", `${(x * 100).toFixed(1)}%`);
    el.style.setProperty("--my", `${(y * 100).toFixed(1)}%`);
    el.dataset.active = "true";
  };
  const onPointerLeave = () => {
    const el = ref.current;
    if (!el) return;
    el.style.setProperty("--rx", "0deg");
    el.style.setProperty("--ry", "0deg");
    el.dataset.active = "false";
  };
  return { ref, onPointerMove, onPointerLeave };
}

const TILE: Record<string, string> = { primary: "var(--primary)", success: "#22a55a", warning: "#f59e0b", danger: "#ef4444", info: "#0ea5e9" };

// Numbers inside a value ("PKR 195,500", "13 / 17", "89.4%") count up when they appear or change.
const NUM = /\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?/g;
type NumInfo = { v: number; dec: number; grouped: boolean };
const numInfo = (m: string): NumInfo => ({ v: parseFloat(m.replace(/,/g, "")), dec: (m.split(".")[1] ?? "").length, grouped: m.includes(",") });
const fmtNum = (n: number, i: NumInfo) =>
  i.grouped ? n.toLocaleString("en-US", { minimumFractionDigits: i.dec, maximumFractionDigits: i.dec }) : n.toFixed(i.dec);
const prefersReducedMotion = () => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export function CountUp({ value, duration = 900 }: { value: React.ReactNode; duration?: number }) {
  const text = typeof value === "number" ? String(value) : typeof value === "string" ? value : null;
  const [shown, setShown] = React.useState(() =>
    text && !prefersReducedMotion() ? text.replace(NUM, (m) => fmtNum(0, numInfo(m))) : text,
  );
  const shownRef = React.useRef(shown);
  shownRef.current = shown;
  React.useEffect(() => {
    if (text == null) return;
    const targets = (text.match(NUM) ?? []).map(numInfo);
    const fromText = shownRef.current ?? "";
    const from = (fromText.match(NUM) ?? []).map(numInfo);
    if (!targets.length || prefersReducedMotion() || fromText === text) {
      setShown(text);
      return;
    }
    const starts = from.length === targets.length ? from.map((f) => f.v) : targets.map(() => 0);
    const t0 = performance.now();
    let raf = 0;
    const step = (now: number) => {
      const p = Math.min(1, (now - t0) / duration);
      const e = 1 - Math.pow(1 - p, 3); // ease-out: quick start, gentle landing
      let k = 0;
      setShown(p === 1 ? text : text.replace(NUM, () => {
        const t = targets[k];
        const v = starts[k] + (t.v - starts[k]) * e;
        k++;
        return fmtNum(t.dec ? v : Math.round(v), t);
      }));
      if (p < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [text, duration]);
  return <>{text == null ? value : shown}</>;
}

export function StatCard({
  label,
  value,
  icon,
  hint,
  tone = "primary",
  loading,
}: {
  label: string;
  value: React.ReactNode;
  icon: React.ReactNode;
  hint?: React.ReactNode;
  tone?: "primary" | "success" | "warning" | "danger" | "info";
  loading?: boolean;
}) {
  return (
    <Card className="tilt-pop p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[13px] font-medium text-muted">{label}</p>
          {loading ? <Skeleton className="mt-2 h-7 w-24" /> : <p className="num mt-1 truncate text-[26px] font-bold leading-tight tracking-tight tabular"><CountUp value={value} /></p>}
          {hint && !loading && <div className="mt-1 text-xs text-muted">{hint}</div>}
        </div>
        <div className="icon-tile grid size-11 shrink-0 place-items-center rounded-[12px] [&_svg]:relative [&_svg]:z-10 [&_svg]:size-5" style={{ "--tile": TILE[tone] } as React.CSSProperties}>
          {icon}
        </div>
      </div>
    </Card>
  );
}
