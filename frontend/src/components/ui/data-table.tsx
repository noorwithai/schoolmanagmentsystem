import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Inbox } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { Button } from "./button";
import { Empty, Skeleton } from "./primitives";

export type Column<T> = {
  key: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  sortValue?: (row: T) => string | number | null | undefined;
  className?: string;
  align?: "left" | "right" | "center";
};

/**
 * Table with client-side sorting. Pagination is either client-side (all rows given)
 * or server-side (pass `total`, `page`, `onPage`).
 */
export function DataTable<T>({
  columns,
  rows,
  loading,
  rowKey,
  onRowClick,
  empty = "No records found",
  pageSize = 25,
  total,
  page,
  onPage,
  dense,
}: {
  columns: Column<T>[];
  rows: T[] | undefined;
  loading?: boolean;
  rowKey: (r: T) => string | number;
  onRowClick?: (r: T) => void;
  empty?: ReactNode;
  pageSize?: number;
  total?: number;
  page?: number;
  onPage?: (p: number) => void;
  dense?: boolean;
}) {
  const [sort, setSort] = useState<{ key: string; dir: 1 | -1 } | null>(null);
  const [localPage, setLocalPage] = useState(1);
  const serverSide = onPage !== undefined;
  const sorted = useMemo(() => {
    const data = rows ?? [];
    if (!sort) return data;
    const col = columns.find((c) => c.key === sort.key);
    if (!col?.sortValue) return data;
    return [...data].sort((a, b) => {
      const va = col.sortValue!(a) ?? "";
      const vb = col.sortValue!(b) ?? "";
      return (va < vb ? -1 : va > vb ? 1 : 0) * sort.dir;
    });
  }, [rows, sort, columns]);
  const current = serverSide ? (page ?? 1) : localPage;
  const count = serverSide ? (total ?? 0) : sorted.length;
  const pages = Math.max(1, Math.ceil(count / pageSize));
  const visible = serverSide ? sorted : sorted.slice((current - 1) * pageSize, current * pageSize);
  const go = (p: number) => (serverSide ? onPage!(p) : setLocalPage(p));
  const pad = dense ? "px-3 py-1.5" : "px-4 py-2.5";

  return (
    <div className="surface-3d overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="border-b border-[var(--hairline)] bg-surface-2/60 text-xs text-muted">
            <tr>
              {columns.map((c) => (
                <th
                  key={c.key}
                  scope="col"
                  className={cn(pad, "whitespace-nowrap text-start font-medium", c.align === "right" && "text-end", c.align === "center" && "text-center", c.className)}
                >
                  {c.sortValue ? (
                    <button
                      className="inline-flex items-center gap-1 hover:text-text"
                      onClick={() =>
                        setSort((s) => (s?.key === c.key ? (s.dir === 1 ? { key: c.key, dir: -1 } : null) : { key: c.key, dir: 1 }))
                      }
                    >
                      {c.header}
                      {sort?.key === c.key && (sort.dir === 1 ? <ArrowUp className="size-3" /> : <ArrowDown className="size-3" />)}
                    </button>
                  ) : (
                    c.header
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--hairline)]">
            {loading
              ? Array.from({ length: 6 }).map((_, i) => (
                  <tr key={i}>
                    {columns.map((c) => (
                      <td key={c.key} className={pad}>
                        <Skeleton className="h-4 w-full max-w-40" />
                      </td>
                    ))}
                  </tr>
                ))
              : visible.map((r) => (
                  <tr
                    key={rowKey(r)}
                    onClick={onRowClick ? () => onRowClick(r) : undefined}
                    className={cn(onRowClick && "row-link cursor-pointer")} // hover motion: index.css "table rows"
                  >
                    {columns.map((c, ci) => (
                      <td
                        key={c.key}
                        className={cn(pad, c.align === "right" && "text-end tabular", c.align === "center" && "text-center", c.className)}
                      >
                        {/* the first cell of a clickable row slides toward the content on hover */}
                        {onRowClick && ci === 0 ? <span className="row-lead">{c.cell(r)}</span> : c.cell(r)}
                      </td>
                    ))}
                  </tr>
                ))}
          </tbody>
        </table>
      </div>
      {!loading && visible.length === 0 && (typeof empty === "string" ? <Empty icon={<Inbox />} title={empty} /> : empty)}
      {count > pageSize && (
        <div className="flex items-center justify-between border-t border-border px-4 py-2 text-xs text-muted">
          <span className="num">
            {(current - 1) * pageSize + 1}–{Math.min(current * pageSize, count)} of {count}
          </span>
          <div className="flex items-center gap-1">
            <Button variant="ghost" size="icon-sm" disabled={current <= 1} onClick={() => go(current - 1)} aria-label="Previous page">
              <ChevronLeft className="rtl:rotate-180" />
            </Button>
            <span className="num px-2">
              {current} / {pages}
            </span>
            <Button variant="ghost" size="icon-sm" disabled={current >= pages} onClick={() => go(current + 1)} aria-label="Next page">
              <ChevronRight className="rtl:rotate-180" />
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
