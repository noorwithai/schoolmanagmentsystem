/**
 * Sliding selection pills.
 *
 * Every tab strip ([role="tablist"]) and every container marked [data-glide] gets a pill that glides
 * to its active item instead of jumping. This works app-wide without touching the pages: one observer
 * watches for an item becoming active (Radix tabs set data-state, NavLink sets aria-current) and
 * writes the active item's box into CSS variables on the container. The pill itself is the
 * container's ::before (see index.css), so if this script never runs nothing breaks; the active
 * item is simply highlighted without the slide.
 */

const CONTAINERS = '[role="tablist"], [data-glide]';

function activeItem(c: HTMLElement): HTMLElement | null {
  return c.getAttribute("role") === "tablist"
    ? c.querySelector<HTMLElement>(':scope > [role="tab"][data-state="active"]')
    : c.querySelector<HTMLElement>('[aria-current="page"]');
}

/** Layout offset of `el` inside `c`. Uses offsetTop/Left, which ignore transforms (cards tilt). */
function offsetWithin(el: HTMLElement, c: HTMLElement): { x: number; y: number } | null {
  let x = 0;
  let y = 0;
  let n: HTMLElement | null = el;
  while (n && n !== c) {
    x += n.offsetLeft;
    y += n.offsetTop;
    const parent = n.offsetParent as HTMLElement | null;
    if (parent && parent !== c && !c.contains(parent)) return null;
    if (parent && parent !== c) {
      x += parent.clientLeft;
      y += parent.clientTop;
    }
    n = parent;
  }
  return n === c ? { x, y } : null;
}

const watched = new WeakSet<Element>();
let resizeObs: ResizeObserver | null = null;
let queued = false;

function update() {
  queued = false;
  document.querySelectorAll<HTMLElement>(CONTAINERS).forEach((c) => {
    if (!watched.has(c)) {
      watched.add(c);
      resizeObs?.observe(c);
    }
    const a = activeItem(c);
    const at = a && a.offsetWidth ? offsetWithin(a, c) : null;
    if (!a || !at) {
      c.removeAttribute("data-glide-on");
      return;
    }
    c.style.setProperty("--gx", `${at.x}px`);
    c.style.setProperty("--gy", `${at.y}px`);
    c.style.setProperty("--gw", `${a.offsetWidth}px`);
    c.style.setProperty("--gh", `${a.offsetHeight}px`);
    if (!c.hasAttribute("data-glide-on")) c.setAttribute("data-glide-on", "");
    // just clicked: the item under the pointer is now the active one, so the hover pill steps aside
    if (a.matches(":hover")) c.removeAttribute("data-hover-on");
  });
}

function schedule() {
  if (queued) return;
  queued = true;
  requestAnimationFrame(update);
}

/* Hover pill: while the pointer is over a [data-glide] container, a second, fainter pill follows the
   item under it (sliding from item to item rather than blinking). It hides over the active item, which
   already has its own pill, and when the pointer leaves. The first appearance fades in on the spot:
   the slide transition only applies once data-hover-on is set. */
function hoverItem(e: PointerEvent) {
  if (e.pointerType === "touch") return;
  const t = e.target as Element | null;
  const c = t?.closest<HTMLElement>("[data-glide]");
  if (!c) return;
  const item = t!.closest<HTMLElement>(".nav-item");
  const at = item && c.contains(item) && item.getAttribute("aria-current") !== "page" ? offsetWithin(item, c) : null;
  if (!item || !at) {
    c.removeAttribute("data-hover-on");
    return;
  }
  const wasOn = c.hasAttribute("data-hover-on");
  c.style.setProperty("--hx", `${at.x}px`);
  c.style.setProperty("--hy", `${at.y}px`);
  c.style.setProperty("--hw", `${item.offsetWidth}px`);
  c.style.setProperty("--hh", `${item.offsetHeight}px`);
  if (!wasOn) requestAnimationFrame(() => item.matches(":hover") && c.setAttribute("data-hover-on", ""));
}
function leaveContainer(e: PointerEvent) {
  const c = (e.target as Element | null)?.closest?.<HTMLElement>("[data-glide]");
  if (c && !(e.relatedTarget instanceof Node && c.contains(e.relatedTarget))) c.removeAttribute("data-hover-on");
}

let installed = false;
export function installGlide() {
  if (installed || typeof window === "undefined") return;
  installed = true;
  resizeObs = new ResizeObserver(schedule);
  // Only these attributes: the tilt effect writes data-active and inline styles many times a second.
  new MutationObserver(schedule).observe(document.body, {
    subtree: true,
    childList: true,
    attributes: true,
    attributeFilter: ["data-state", "aria-current"],
  });
  window.addEventListener("resize", schedule);
  document.addEventListener("pointerover", hoverItem);
  document.addEventListener("pointerout", leaveContainer);
  document.fonts?.ready.then(schedule);
  schedule();
}
