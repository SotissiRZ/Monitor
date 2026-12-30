// Explorateur de courbes, pour un site ou pour comparer tous les sites (site = null) : périodes, zoom à la souris, curseur commun, seuils, incidents, statistiques, export.
import uPlot from "../vendor/uPlot.esm.js";
import { api } from "./api.js";
import { $, duree, el, heure } from "./dom.js";
import { placerBulle } from "./graphique.js";
import { icone } from "./icones.js";

const PERIODES = [[1, "1 h"], [6, "6 h"], [24, "24 h"], [168, "7 j"], [720, "30 j"], [2160, "90 j"]];
const MAX_SERIES = 8;
const vue = { site: null, heures: 24, plage: null, precedentes: [], masquees: new Set(), donnees: null, demande: 0 };
let zone = null, traces = [];

const css = nom => getComputedStyle(document.documentElement).getPropertyValue(nom).trim();
const voile = (couleur, opacite) => couleur + Math.round(opacite * 255).toString(16).padStart(2, "0");
const nombre = (v, d) => v.toLocaleString("fr-FR", { maximumFractionDigits: d });
const valeur = (v, unite) => v === null || v === undefined ? "—"
  : unite === "ms" ? (v < 1000 ? `${nombre(v, 0)} ms` : `${nombre(v / 1000, 2)} s`)
  : `${nombre(v, v < 10 ? 2 : 1)} ${unite}`.trim();
const plage = () => vue.plage || (t => [t - vue.heures * 3600, t])(Math.floor(Date.now() / 1000));

export const heuresAffichees = () => vue.heures;

export function ouvrirCourbes(conteneur, site) {
  if (vue.site !== site || !vue.donnees) Object.assign(vue, { site, plage: null, precedentes: [], donnees: null, masquees: new Set() });
  zone = conteneur;
  return actualiser();
}

export function fermerCourbes() {
  traces.forEach(t => t.destroy());
  traces = [];
  zone = null;
  vue.donnees = null;
  $("bulle").hidden = true;
}

export async function actualiser() {
  if (!zone) return;
  const demande = ++vue.demande, [debut, fin] = plage();
  const patience = setTimeout(() => { if (zone) $("c-etat").textContent = "Chargement…"; }, 400);
  let d;
  try { d = await api(`${vue.site ? `/api/plateformes/${vue.site}/courbes` : "/api/comparaison"}?debut=${Math.floor(debut)}&fin=${Math.ceil(fin)}`); }
  catch (e) { if (zone && demande === vue.demande) $("c-etat").textContent = e.message; return; }
  finally { clearTimeout(patience); }
  if (!zone || demande !== vue.demande) return;   // une demande plus récente est partie entre-temps
  vue.donnees = d;
  dessiner();
}

// Mise à jour automatique : seulement en direct, et jamais pendant une sélection à la souris.
export function rafraichirDirect() {
  if (zone && !vue.plage && !traces.some(t => t.select.width > 0)) actualiser();
}

function allerA(nouvelle, memoriser = true) {
  if (memoriser) vue.precedentes.push(vue.plage);
  vue.plage = nouvelle;
  actualiser();
}

function decaler(sens) {
  const [a, b] = plage(), pas = (b - a) / 2 * sens, t = Date.now() / 1000;
  const fin = Math.min(b + pas, t);
  allerA([fin - (b - a), fin]);
}

export function barreCourbes(changerPeriode) {
  const local = ts => { const d = new Date(ts * 1000); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };
  const du = el("input", { type: "datetime-local", "aria-label": "Début" }), au = el("input", { type: "datetime-local", "aria-label": "Fin" });
  const perso = el("form", { class: "perso", hidden: "", onsubmit: ev => {
    ev.preventDefault();
    const a = new Date(du.value) / 1000, b = new Date(au.value) / 1000;
    if (a && b && b - a >= 300) allerA([a, b]); else $("c-etat").textContent = "La fin doit suivre le début d'au moins 5 minutes.";
  } }, "Du ", du, " au ", au, el("button", {}, "Afficher"));
  return el("div", { class: "barre" },
    el("div", { class: "segments", role: "group", "aria-label": "Période" },
      PERIODES.map(([h, t]) => el("button", { "data-heures": h, onclick: () => {
        Object.assign(vue, { heures: h, plage: null, precedentes: [] });
        actualiser(); changerPeriode();
      } }, t)),
      el("button", { id: "c-perso", "aria-expanded": "false", onclick: ev => {
        perso.hidden = !perso.hidden;
        ev.currentTarget.setAttribute("aria-expanded", String(!perso.hidden));
        const [a, b] = plage(); du.value = local(a); au.value = local(b);
      } }, icone("calendrier"), "Dates")),
    el("div", { class: "groupe" },
      el("button", { "aria-label": "Reculer dans le temps", title: "Reculer", class: "carre", onclick: () => decaler(-1) }, icone("gauche")),
      el("button", { id: "c-avancer", "aria-label": "Avancer dans le temps", title: "Avancer", class: "carre", onclick: () => decaler(1) }, icone("fleche")),
      el("button", { id: "c-retour", onclick: () => { vue.plage = vue.precedentes.pop() ?? null; actualiser(); } }, icone("retour"), "Annuler le zoom"),
      el("button", { onclick: exporter }, icone("telecharger"), "Exporter")),
    perso, el("p", { id: "c-etat", class: "doux", role: "status" }));
}

function majBarre() {
  const d = vue.donnees;
  document.querySelectorAll("[data-heures]").forEach(b => b.setAttribute("aria-pressed", String(!vue.plage && Number(b.dataset.heures) === vue.heures)));
  $("c-retour").disabled = !vue.plage && !vue.precedentes.length;
  $("c-avancer").disabled = !vue.plage;
  const pas = d.graphes[0].pas;
  $("c-etat").replaceChildren(el("span", { class: `direct ${vue.plage ? "inconnu" : "ok"}` }, vue.plage ? "Période figée" : "En direct"),
    ` Du ${heure(d.debut, true)} au ${heure(d.fin, true)}, un point toutes les ${pas < 3600 ? `${pas / 60} min` : `${pas / 3600} h`}. Glissez sur une courbe pour zoomer, double-cliquez pour revenir.`);
}

// En direct, l'axe commence à la première mesure : inutile d'écraser deux heures de courbe derrière un grand vide.
function debutAxe(g) {
  const { debut, fin } = vue.donnees, premier = g.temps[0];
  return !vue.plage && g.temps.length > 1 && premier - debut > (fin - debut) * .1 ? Math.min(premier, fin - 900) : debut;
}

const visible = (g, s) => !vue.masquees.has(`${g.id}/${s.nom}`);

// Au-delà de huit services, garder les plus chargés. La couleur suit le nom, pas le rang.
function retenues(g) {
  if (g.series.length <= MAX_SERIES) return g.series;
  const forts = new Set([...g.series].sort((a, b) => (b.stats?.max ?? 0) - (a.stats?.max ?? 0)).slice(0, MAX_SERIES));
  return g.series.filter(s => forts.has(s));
}

// Fond : incidents, contrôles ratés, déploiements, seuil d'alerte.
function reperes(g) {
  return u => {
    const { ctx, bbox } = u, r = devicePixelRatio, d = vue.donnees, debut = debutAxe(g);
    const x = t => Math.max(bbox.left, Math.min(bbox.left + bbox.width, u.valToPos(t, "x", true)));
    ctx.save();
    for (const i of d.incidents.filter(i => (i.fin ?? d.fin) >= debut)) {
      const a = x(i.debut), b = Math.max(x(i.fin ?? d.fin), a + 2 * r);
      ctx.fillStyle = voile(css(`--${i.gravite}`), .16);
      ctx.fillRect(a, bbox.top, b - a, bbox.height);
      ctx.fillStyle = css(`--${i.gravite}`);
      ctx.fillRect(a, bbox.top, b - a, 3 * r);
    }
    if (g.id === "reponse") {
      ctx.fillStyle = voile(css("--critique"), .6);
      for (const t of d.echecs) if (t >= debut) ctx.fillRect(x(t) - r, bbox.top, 2 * r, bbox.height);
    }
    ctx.strokeStyle = css("--doux"); ctx.lineWidth = r; ctx.setLineDash([2 * r, 3 * r]);
    for (const p of d.deploiements.filter(p => p.ts >= debut)) { ctx.beginPath(); ctx.moveTo(x(p.ts), bbox.top); ctx.lineTo(x(p.ts), bbox.top + bbox.height); ctx.stroke(); }
    if (g.seuil && g.seuil <= u.scales.y.max) {
      const y = u.valToPos(g.seuil, "y", true);
      ctx.strokeStyle = css("--critique"); ctx.setLineDash([6 * r, 4 * r]);
      ctx.beginPath(); ctx.moveTo(bbox.left, y); ctx.lineTo(bbox.left + bbox.width, y); ctx.stroke();
    }
    ctx.restore();
  };
}

function bulle(g, series) {
  return u => {
    const i = u.cursor.idx;
    if (i === null || i === undefined || !u.over.matches(":hover")) { if (!document.querySelector(".u-over:hover")) $("bulle").hidden = true; return; }
    const t = g.temps[i], d = vue.donnees, r = u.over.getBoundingClientRect();
    placerBulle(r.left + u.cursor.left, r.top + u.cursor.top, [
      el("b", {}, heure(t, true)),
      ...series.filter(s => visible(g, s)).map(s => el("div", {}, el("i", { style: { background: s.couleur } }), `${s.nom} : ${valeur(s.moy[i], g.unite)}`,
        s.max[i] !== s.min[i] ? ` (${valeur(s.min[i], g.unite)} à ${valeur(s.max[i], g.unite)})` : "")),
      ...(g.id === "reponse" && d.echecs.includes(t) ? [el("div", {}, "Contrôle en échec")] : []),
      ...d.incidents.filter(x => x.debut <= t + g.pas && (x.fin ?? d.fin) >= t).slice(0, 3).map(x => el("div", {}, `Incident : ${x.titre}`)),
      ...d.deploiements.filter(x => Math.abs(x.ts - t) <= g.pas).slice(0, 2).map(x => el("div", {}, x.titre)),
    ]);
  };
}

function tracer(g, series, hote, largeur) {
  const axe = { stroke: css("--doux"), font: "12px Geist, system-ui", grid: { stroke: css("--trait"), width: 1 }, ticks: { show: false } };
  const lignes = [{}], donnees = [g.temps], bandes = [], debut = debutAxe(g), fin = vue.donnees.fin;
  // Points seulement quand ils sont trop rares pour former une ligne.
  const points = { show: g.temps.length < 12, size: 5 };
  for (const s of series) {
    const n = donnees.length, show = visible(g, s);
    // La bande claire va du minimum au maximum : une moyenne seule cacherait les pics.
    lignes.push({ label: s.nom, stroke: s.couleur, width: 2, show, points });
    donnees.push(s.moy);
    if (g.id === "comparaison") continue;   // plusieurs bandes superposées seraient illisibles ; l'écart reste dans la bulle
    lignes.push({ stroke: "transparent", show, points: { show: false } }, { stroke: "transparent", show, points: { show: false } });
    donnees.push(s.max, s.min);
    bandes.push({ series: [n + 1, n + 2], fill: voile(s.couleur, .14) });
  }
  const jours = fin - debut > 86400 * 2;
  const u = new uPlot({
    width: largeur, height: ["reponse", "comparaison"].includes(g.id) ? 300 : 200, legend: { show: false }, padding: [10, 12, 0, 0],
    scales: {
      x: { min: debut, max: fin, range: () => [debut, fin] },
      y: { range: (_, __, max) => {
        const haut = Math.max(max ?? 0, g.unite === "%" ? 5 : 1) * 1.1;
        return [0, g.unite === "%" ? Math.min(100, haut) : haut];
      } },
    },
    axes: [
      { ...axe, space: 80, size: 30, values: (_, v) => v.map(t => new Date(t * 1000).toLocaleString("fr-FR", jours
        ? { day: "numeric", month: "short", ...(new Date(t * 1000).getHours() ? { hour: "2-digit", minute: "2-digit" } : {}) } : { hour: "2-digit", minute: "2-digit" })) },
      { ...axe, size: g.unite === "par min" ? 74 : 58, values: (_, v) => v.map(x => valeur(x, g.unite)) }],
    series: lignes, bands: bandes,
    cursor: { sync: { key: "monitor", scales: ["x", null] }, drag: { x: true, y: false, setScale: false }, y: false,
      bind: { dblclick: () => () => { if (vue.plage || vue.precedentes.length) { vue.plage = null; vue.precedentes = []; actualiser(); } return null; } } },
    hooks: {
      drawAxes: [reperes(g)], setCursor: [bulle(g, series)],
      setSelect: [u => {
        const { left, width } = u.select;
        if (width < 8 || !u.over.matches(":hover, :active")) return;
        const a = u.posToVal(left, "x"), b = u.posToVal(left + width, "x"), milieu = (a + b) / 2;
        u.setSelect({ left: 0, width: 0, top: 0, height: 0 }, false);
        allerA(b - a < 600 ? [milieu - 300, Math.min(milieu + 300, Date.now() / 1000)] : [a, b]);
      }],
    },
  }, donnees, hote);
  return u;
}

// Comparaison : la liste des sites donne déjà les chiffres, une légende cliquable suffit.
function legende(g, series, redessiner) {
  return el("div", { class: "legende" }, series.map(s => el("button", { class: "serie", "aria-pressed": visible(g, s), title: "Afficher ou masquer", onclick: () => {
    const cle = `${g.id}/${s.nom}`;
    if (!vue.masquees.delete(cle)) vue.masquees.add(cle);
    redessiner();
  } }, el("i", { style: { background: s.couleur } }), s.nom)));
}

function statistiques(g, series, redessiner) {
  const dispo = g.id === "reponse" ? vue.donnees.disponibilite : null;
  return el("table", { class: "stats" },
    el("thead", {}, el("tr", {}, ["", ...(dispo ? ["En ligne"] : []), "Minimum", "Moyenne", "95 % du temps, sous", "Maximum"].map((t, i) => el("th", { class: i ? "n" : null, scope: "col" }, t)))),
    el("tbody", {}, series.map(s => el("tr", {},
      el("td", {}, el("button", { class: "serie", "aria-pressed": visible(g, s), title: "Afficher ou masquer", onclick: () => {
        const cle = `${g.id}/${s.nom}`;
        if (!vue.masquees.delete(cle)) vue.masquees.add(cle);
        redessiner();
      } }, el("i", { style: { background: s.couleur } }), s.nom)),
      dispo && el("td", { class: "n" }, dispo[s.nom] === null ? "—" : `${nombre(Math.floor(dispo[s.nom] * 100) / 100, 2)} %`),
      ["min", "moy", "p95", "max"].map(c => el("td", { class: "n" }, valeur(s.stats?.[c], g.unite)))))));
}

function dessiner() {
  const defilement = scrollY;
  traces.forEach(t => t.destroy());
  traces = [];
  majBarre();
  zone.style.minHeight = `${zone.offsetHeight}px`;   // évite un saut de page pendant le remplacement
  zone.replaceChildren();
  // Une couleur par nom de service, la même sur tous les graphiques de ressources.
  const services = [...new Set(vue.donnees.graphes.filter(g => ["cpu", "memoire", "disque"].includes(g.id)).flatMap(g => g.series.map(s => s.nom)))].sort();
  const aTracer = [];   // mesurer après la mise en page complète : la largeur d'une carte dépend de ses voisines
  for (const g of vue.donnees.graphes) {
    const series = retenues(g).map(s => {
      const rang = services.includes(s.nom) ? services.indexOf(s.nom) : g.series.indexOf(s);
      return { ...s, couleur: css(`--s${rang % MAX_SERIES + 1}`) };
    });
    const hote = el("div", { role: "img", "aria-label": `${g.titre}. Valeurs dans le tableau qui suit.` });
    const carte = el("div", { class: `carte courbe${["reponse", "comparaison"].includes(g.id) ? " large" : ""}` },
      el("div", { class: "ligne" }, el("h3", {}, g.titre, debutAxe(g) > vue.donnees.debut && el("span", { class: "depuis" }, `mesuré depuis ${heure(debutAxe(g), vue.donnees.fin - debutAxe(g) > 43200)}`)), g.seuil ? el("span", { class: "seuil doux" }, el("i", {}), `Alerte à ${valeur(g.seuil, g.unite)}`) : null),
      g.id === "comparaison" ? [legende(g, series, dessiner), hote] : [hote, statistiques(g, series, dessiner)],
      series.length < g.series.length && el("p", { class: "doux" }, `${series.length} séries les plus hautes sur ${g.series.length}. L'export CSV les contient tous.`));
    zone.append(carte);
    if (g.temps.length < 2) { hote.append(el("p", { class: "doux" }, "Pas assez de mesures sur cette période.")); continue; }
    aTracer.push([g, series, hote]);
  }
  if (vue.site && (vue.donnees.incidents.length || vue.donnees.deploiements.length)) zone.append(el("div", { class: "carte large" }, el("h3", {}, "Événements sur la période"),
    el("ul", { class: "points" }, [...vue.donnees.incidents.map(i => [i.debut, `${i.titre} (${i.fin ? duree(i.fin - i.debut) : "en cours"})`]), ...vue.donnees.deploiements.map(p => [p.ts, p.titre])]
      .sort((a, b) => b[0] - a[0]).slice(0, 15).map(([t, texte]) => el("li", {}, el("button", { onclick: () => allerA([t - 1800, Math.min(t + 1800, Date.now() / 1000)]) }, heure(t, true)), el("span", {}, texte))))));
  traces = aTracer.map(([g, series, hote]) => tracer(g, series, hote, hote.clientWidth));
  zone.style.minHeight = "";
  scrollTo({ top: defilement, behavior: "instant" });
}

function exporter() {
  if (!vue.donnees) return;
  // Un nom de service commençant par = + - @ serait exécuté comme une formule par Excel.
  const texte = v => `"${String(v).replace(/^[=+\-@]/, "'$&").replaceAll('"', '""')}"`, decimal = v => v === null ? "" : String(v).replace(".", ",");
  const lignes = ["Date;Mesure;Série;Unité;Moyenne;Minimum;Maximum"];
  for (const g of vue.donnees.graphes) for (const s of g.series) g.temps.forEach((t, i) => {
    if (s.moy[i] !== null) lignes.push([new Date(t * 1000).toISOString(), texte(g.titre), texte(s.nom), g.unite, decimal(s.moy[i]), decimal(s.min[i]), decimal(s.max[i])].join(";"));
  });
  const lien = el("a", { href: URL.createObjectURL(new Blob(["\ufeff" + lignes.join("\r\n")], { type: "text/csv" })), download: `${vue.site ?? "comparaison"}-${new Date(vue.donnees.debut * 1000).toISOString().slice(0, 10)}.csv` });
  lien.click();
  setTimeout(() => URL.revokeObjectURL(lien.href), 1000);
}

let attente = 0;
addEventListener("resize", () => { clearTimeout(attente); attente = setTimeout(() => { if (zone && vue.donnees) dessiner(); }, 150); });
addEventListener("theme", () => { if (zone && vue.donnees) dessiner(); });
