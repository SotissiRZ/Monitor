export const $ = id => document.getElementById(id);

// Construit du DOM avec du texte brut : les chemins et adresses viennent d'attaquants, jamais d'innerHTML.
export function el(nom, attrs = {}, ...enfants) {
  const svg = ["svg", "path", "line", "circle", "rect"].includes(nom);
  const e = svg ? document.createElementNS("http://www.w3.org/2000/svg", nom) : document.createElement(nom);
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "style") Object.assign(e.style, v);
    else if (v !== null && (v !== false || k.startsWith("aria-"))) e.setAttribute(k, v);
  }
  e.append(...enfants.flat(Infinity).filter(x => x !== null && x !== undefined && x !== false));
  return e;
}
const SIGNES = { ok: "M7 12.500l3.500 3.500 6.500-8", info: "M12 11v6M12 7v.01", inconnu: "M7 12h.01M12 12h.01M17 12h.01" };
export const pastille = ton => el("span", { class: `pastille ${ton}`, "aria-hidden": "true" }, el("svg", { viewBox: "0 0 24 24" }, el("path", { d: SIGNES[ton] || "M12 6v7M12 17.500v.01" })));
export const pluriel = (n, mot, mots = `${mot}s`) => `${n.toLocaleString("fr-FR")} ${n > 1 ? mots : mot}`;
export const point = (ton, texte) => el("li", {}, pastille(ton), el("span", {}, texte));
export const pct = v => v === null || v === undefined ? "—" : `${(Math.floor(v * 100) / 100).toLocaleString("fr-FR")} %`;
export const ms = v => v === null || v === undefined ? "—" : v < 1000 ? `${Math.round(v)} ms` : `${(v / 1000).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} s`;
export const heure = (ts, long) => new Date(ts * 1000).toLocaleString("fr-FR", long ? { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" } : { hour: "2-digit", minute: "2-digit" });
export const duree = s => s < 60 ? "moins d'1 min" : s < 3600 ? `${Math.floor(s / 60)} min` : s < 86400 ? `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min` : `${Math.floor(s / 86400)} j`;

// `textes` : nombre de premières colonnes à aligner à gauche.
export function tableau(entetes, lignes, textes = 1) {
  return el("table", {},
    el("thead", {}, el("tr", {}, entetes.map((t, i) => el("th", { class: i >= textes ? "n" : null, scope: "col" }, t)))),
    el("tbody", {}, lignes.map(l => el("tr", {}, l.map((c, i) => el("td", { class: i >= textes ? "n" : null }, c instanceof Node ? c : String(c)))))));
}
