import { carte, carteAlerte, entete, historique, segments, vide } from "../composants.js";
import { el, pastille } from "../dom.js";
import { conseils, courriels, etat, reelles } from "../etat.js";

let filtre = "tout", site = "";

export function monter(z) {
  const barre = el("div", { class: "barre" }), corps = el("div", {});
  z.replaceChildren(entete("Incidents", "Ce qui demande votre attention, puis les 30 derniers jours."), barre, corps);

  return function maj() {
    const d = etat.donnees, garde = a => !site || a.plateforme === site;
    if (site && !d.plateformes.some(p => p.id === site)) site = "";
    const ouverts = reelles().filter(garde), passes = d.journal.filter(garde), aide = conseils().filter(garde);
    const choix = { tout: "Tout", pannes: "Pannes", ...(d.plateformes.some(p => p.railway) ? { deploiements: "Mises à jour" } : {}) };
    if (!barre.contains(document.activeElement) || document.activeElement.tagName !== "SELECT") barre.replaceChildren(
      segments("Historique affiché", ...Object.entries(choix).map(([cle, nom]) => el("button", { "aria-pressed": filtre === cle, onclick: () => { filtre = cle; maj(); } }, nom))),
      el("select", { "aria-label": "Site", onchange: ev => { site = ev.target.value; ev.target.blur(); maj(); } }, el("option", { value: "" }, "Tous les sites"), d.plateformes.map(p => el("option", { value: p.id, selected: site === p.id }, p.nom))));
    const vus = passes.filter(a => filtre === "tout" || (filtre === "deploiements" ? a.cle.startsWith("version:") : a.cle.startsWith("panne:")));
    corps.replaceChildren(
      ouverts.length ? carte(`En cours (${ouverts.length})`, el("div", { class: "pile" }, ouverts.map(carteAlerte)))
        : el("section", { class: "carte calme" }, pastille("ok"), el("div", {}, el("h2", {}, "Aucun problème en cours"), el("p", { class: "doux" }, courriels().ton === "ok" ? "Vous recevrez un e-mail si cela change." : "Vous ne recevez pas d'e-mails d'alerte pour l'instant : voir Réglages."))),
      carte("Historique", vus.length ? historique(vus) : vide("inconnu", "Rien à afficher", "Aucun événement ne correspond sur 30 jours.")),
      ...(aide.length ? [carte("Conseils d'amélioration", el("div", { class: "pile" }, aide.map(carteAlerte)))] : []));
  };
}
