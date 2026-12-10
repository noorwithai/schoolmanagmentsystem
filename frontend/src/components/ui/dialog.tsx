import * as D from "@radix-ui/react-dialog";
import { AlertTriangle, X } from "lucide-react";
import { useId, useLayoutEffect, useState, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { Button } from "./button";
import { Textarea } from "./primitives";

/**
 * Most screens close a dialog by unmounting it (`{edit && <EditDialog open … />}`), which removes it
 * before any closing animation could run. So when a dialog leaves the page while still showing, a
 * lifeless copy of it is left behind just long enough to play the close animation (index.css:
 * `.animate-pop[data-state="closed"]`). Dialogs closed by Radix itself animate on their own; their
 * nodes are already gone by the time this runs, so they get no copy.
 */
function leaveGhosts(key: string) {
  const nodes = [...document.querySelectorAll<HTMLElement>(`[data-dialog-key="${key}"]`)];
  if (!nodes.length) return;
  const ghosts = nodes.map((n) => {
    const g = n.cloneNode(true) as HTMLElement;
    // keep what was typed: cloneNode copies attributes, not the live values of fields
    const live = n.querySelectorAll<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>("input, textarea, select");
    g.querySelectorAll<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>("input, textarea, select").forEach((f, i) => {
      f.value = live[i]?.value ?? f.value;
    });
    g.querySelectorAll("[id]").forEach((e) => e.removeAttribute("id"));
    g.removeAttribute("id");
    g.removeAttribute("data-dialog-key");
    g.setAttribute("data-state", "closed");
    g.setAttribute("aria-hidden", "true");
    g.setAttribute("inert", "");
    g.style.pointerEvents = "none";
    return g;
  });
  // Only once React has really removed the originals: in development StrictMode re-runs effects on a
  // dialog that stays open, and that must not leave a copy behind.
  queueMicrotask(() => {
    if (nodes.some((n) => n.isConnected)) return;
    for (const g of ghosts) {
      document.body.appendChild(g);
      const done = () => g.remove();
      g.addEventListener("animationend", done, { once: true });
      setTimeout(done, 400);
    }
  });
}

export function Dialog({
  open,
  onOpenChange,
  title,
  description,
  children,
  footer,
  size = "md",
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  title: string;
  description?: string;
  children?: ReactNode;
  footer?: ReactNode;
  size?: "sm" | "md" | "lg" | "xl";
}) {
  const widths = { sm: "max-w-md", md: "max-w-lg", lg: "max-w-2xl", xl: "max-w-4xl" };
  const key = useId();
  useLayoutEffect(() => () => leaveGhosts(key), [key]);
  return (
    <D.Root open={open} onOpenChange={onOpenChange}>
      <D.Portal>
        <D.Overlay data-dialog-key={key} className="animate-fade fixed inset-0 z-50 bg-black/30 backdrop-blur-[6px]" />
        <D.Content
          data-dialog-key={key}
          className={cn(
            // frosted sheet, a little more opaque than cards so forms stay easy to read over the dimmed page
            "surface-3d animate-pop fixed left-1/2 top-1/2 z-50 flex max-h-[90vh] w-[calc(100%-2rem)] -translate-x-1/2 -translate-y-1/2 flex-col rounded-[22px] shadow-[var(--edge),var(--shadow-3)] [--card-alpha:84%]",
            widths[size],
          )}
        >
          <div className="flex items-start justify-between gap-4 border-b border-[var(--hairline)] px-5 py-4">
            <div>
              <D.Title className="text-base font-semibold">{title}</D.Title>
              {description ? (
                <D.Description className="mt-0.5 text-sm text-muted">{description}</D.Description>
              ) : (
                <D.Description className="sr-only">{title}</D.Description>
              )}
            </div>
            <D.Close asChild>
              <Button variant="ghost" size="icon-sm" aria-label="Close">
                <X />
              </Button>
            </D.Close>
          </div>
          <div className="overflow-y-auto px-5 py-4">{children}</div>
          {footer && <div className="flex justify-end gap-2 rounded-b-[22px] border-t border-[var(--hairline)] bg-surface-2/50 px-5 py-3">{footer}</div>}
        </D.Content>
      </D.Portal>
    </D.Root>
  );
}

/** Confirmation dialog; when `requireReason` is set the user must type a reason. */
export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  message,
  confirmLabel = "Confirm",
  danger,
  requireReason,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  title: string;
  message: ReactNode;
  confirmLabel?: string;
  danger?: boolean;
  requireReason?: boolean;
  onConfirm: (reason: string) => Promise<unknown> | void;
}) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (!o) setReason("");
        onOpenChange(o);
      }}
      title={title}
      size="sm"
      footer={
        <>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            variant={danger ? "danger" : "default"}
            loading={busy}
            disabled={requireReason && reason.trim().length < 3}
            onClick={async () => {
              setBusy(true);
              try {
                await onConfirm(reason.trim());
                setReason("");
                onOpenChange(false);
              } catch {
                /* caller already reported the error; keep the dialog open */
              } finally {
                setBusy(false);
              }
            }}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="flex gap-3">
        {danger && <AlertTriangle className="mt-0.5 size-5 shrink-0 text-danger" />}
        <div className="text-sm text-muted">{message}</div>
      </div>
      {requireReason && (
        <Textarea
          className="mt-3"
          placeholder="Reason (required, kept in the audit log)"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          autoFocus
        />
      )}
    </Dialog>
  );
}
