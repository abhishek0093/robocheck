// The only motions (design D9), each instant under prefers-reduced-motion.
export const EASE_OUT = "cubic-bezier(.2, .7, .3, 1)";

export function reducedMotion(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Outline: scroll the selected row into view in 150 ms. */
export function scrollRowIntoView(container: HTMLElement, row: HTMLElement, ms = 150): void {
  const top = row.offsetTop - container.offsetTop;
  const bottom = top + row.offsetHeight;
  const view = container.scrollTop;
  let target: number | null = null;
  if (top < view) target = Math.max(0, top - row.offsetHeight);
  else if (bottom > view + container.clientHeight) target = bottom - container.clientHeight + row.offsetHeight;
  if (target === null) return;
  if (reducedMotion()) {
    container.scrollTop = target;
    return;
  }
  const from = view;
  const start = performance.now();
  const tick = (now: number) => {
    const t = Math.min(1, (now - start) / ms);
    container.scrollTop = from + (target! - from) * (1 - (1 - t) ** 3);
    if (t < 1) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

/** Zoom strip: slide its content in from the side it moved toward, in 180 ms. */
export function slide(el: HTMLElement, direction: number): void {
  if (reducedMotion() || direction === 0 || typeof el.animate !== "function") return;
  el.animate(
    [{ transform: `translateX(${direction > 0 ? 24 : -24}px)`, opacity: 0.4 }, { transform: "none", opacity: 1 }],
    { duration: 180, easing: EASE_OUT },
  );
}
