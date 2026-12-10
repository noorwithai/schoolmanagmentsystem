import { Lock } from "lucide-react";
import { WEEKDAY_SHORT, type BellT, type EntryT } from "@/lib/staff";
import { cn } from "@/lib/utils";

/** Weekly grid: days down the side, bell slots across. Breaks and assembly are shaded. */
export function TimetableGrid({ bell, days, entries, mode, onCell, highlight }: {
  bell: BellT[];
  days: number[];
  entries: EntryT[];
  mode: "class" | "teacher" | "room";
  onCell?: (weekday: number, slot: BellT, entry: EntryT | undefined) => void;
  highlight?: (e: EntryT) => boolean;
}) {
  const at = new Map(entries.map((e) => [`${e.weekday}:${e.period_id}`, e]));
  return (
    <div className="overflow-x-auto rounded-xl border border-border">
      <table className="w-full min-w-[760px] border-collapse text-sm">
        <thead>
          <tr className="bg-surface-2">
            <th className="w-20 border-b border-border px-2 py-2 text-left text-xs font-medium text-muted">Day</th>
            {bell.map((b) => (
              <th key={b.id} className={cn("border-b border-l border-border px-1 py-2 text-center text-xs font-medium", b.kind !== "period" && "w-14 text-muted")}>
                <div>{b.label}</div>
                <div className="num font-normal text-muted">{b.start_time}–{b.end_time}</div>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {days.map((d, r) => (
            <tr key={d}>
              <th scope="row" className="border-b border-border px-2 py-2 text-left text-xs font-semibold">{WEEKDAY_SHORT[d]}</th>
              {bell.map((b) => {
                if (b.kind !== "period") {
                  return r === 0 ? (
                    <td key={b.id} rowSpan={days.length} className="border-b border-l border-border bg-surface-2 text-center align-middle">
                      <span className="inline-block -rotate-90 whitespace-nowrap text-xs text-muted">{b.label}</span>
                    </td>
                  ) : null;
                }
                const e = at.get(`${d}:${b.id}`);
                const line1 = e ? (mode === "class" ? e.subject : e.section) : "";
                const line2 = e ? (mode === "teacher" ? e.subject : mode === "room" ? e.teacher ?? e.subject : e.teacher ?? "No teacher") : "";
                const Tag = onCell ? "button" : "div";
                return (
                  <td key={b.id} className="h-16 border-b border-l border-border p-0">
                    <Tag
                      {...(onCell ? { type: "button" as const, onClick: () => onCell(d, b, e), "aria-label": `${WEEKDAY_SHORT[d]} ${b.label}${e ? `: ${line1}` : ": empty"}` } : {})}
                      className={cn("flex size-full min-h-16 flex-col items-center justify-center gap-0.5 px-1 text-center",
                        onCell && "hover:bg-primary-soft focus-visible:bg-primary-soft focus-visible:outline-none",
                        e && highlight?.(e) && "bg-amber-500/10")}>
                      {e && <>
                        <span className="flex items-center gap-1 text-xs font-semibold leading-tight">{line1}{e.locked && onCell && <Lock className="size-3 text-muted" aria-label="Locked" />}</span>
                        <span className={cn("text-[11px] leading-tight text-muted", mode === "class" && !e.teacher && "text-amber-700 dark:text-amber-400")}>{line2}</span>
                        {e.room && mode !== "room" && <span className="text-[10px] text-muted">{e.room}</span>}
                      </>}
                    </Tag>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
