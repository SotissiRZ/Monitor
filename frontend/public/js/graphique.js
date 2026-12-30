import { $, el, heure, ms, pluriel } from "./dom.js";

// Petite tendance des cartes. Les minutes en échec laissent un trou et un repère rouge.
export function tendance(points, titre) {
  const L = 240, H = 44, m = 3;
  if (points.length < 2) return el("span", { class: "doux" }, "Mesures en cours…");
  const t0 = points[0].ts, t1 = points.at(-1).ts, max = Math.max(100, ...points.map(p => p.ms || 0));
  const x = t => (t - t0) / (t1 - t0) * L, y = v => m + (1 - v / max) * (H - 2 * m);
  const svg = el("svg", { viewBox: `0 0 ${L} ${H}`, preserveAspectRatio: "none", class: "tendance", role: "img", "aria-label": titre });
  let d = "", leve = true;
  for (const p of points) {
    if (p.ms === null) leve = true;
    else { d += `${leve ? "M" : "L"}${x(p.ts).toFixed(1)} ${y(p.ms).toFixed(1)}`; leve = false; }
    if (p.echecs) svg.append(el("rect", { x: x(p.ts) - 1.5, y: m, width: 3, height: H - 2 * m, fill: "var(--critique)", opacity: .55 }));
  }
  svg.append(el("path", { d, fill: "none", stroke: "var(--s1)", "stroke-width": 1.6, "vector-effect": "non-scaling-stroke", "stroke-linejoin": "round", "stroke-linecap": "round" }));
  const repere = el("line", { y1: m, y2: H - m, stroke: "var(--axe)", visibility: "hidden" });
  svg.append(repere);
  svg.addEventListener("pointermove", ev => {
    const r = svg.getBoundingClientRect(), t = t0 + (ev.clientX - r.left) / r.width * (t1 - t0);
    const p = points.reduce((a, b) => Math.abs(b.ts - t) < Math.abs(a.ts - t) ? b : a);
    repere.setAttribute("x1", x(p.ts)); repere.setAttribute("x2", x(p.ts)); repere.setAttribute("visibility", "visible");
    placerBulle(ev.clientX, ev.clientY, [`${heure(p.ts, true)} : ${p.echecs ? pluriel(p.echecs, "échec") : ms(p.ms)}`]);
  });
  svg.addEventListener("pointerleave", () => { $("bulle").hidden = true; repere.setAttribute("visibility", "hidden"); });
  return svg;
}

export function placerBulle(x, y, contenu) {
  const b = $("bulle");
  b.replaceChildren(...contenu);
  b.hidden = false;
  b.style.left = `${Math.max(8, Math.min(x + 14, innerWidth - b.offsetWidth - 8))}px`;
  b.style.top = `${Math.max(8, Math.min(y + 16, innerHeight - b.offsetHeight - 8))}px`;
}
