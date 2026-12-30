import { carte, carteAlerte, entete, vide } from "../composants.js";
import { el } from "../dom.js";
import { conseils, etat, reelles } from "../etat.js";

let filtre = "tout", site = "";

export function monter(z) {
  const barre = el("div", { class: "barre" }), corps = el("div", {});
  z.replaceChildren(entete("Incidents", "Ce qui demande votre attention, puis l'historique des 30 derniers jours."), barre, corps);

  return function maj() {
    const d = etat.donnees, garde = a => !site || a.plateforme === site;
    if (site && !d.plateformes.some(p => p.id === site)) site = "";
    const ouverts = reelles().filter(garde), passes = d.journal.filter(garde), aide = conseils().filter(garde);
    const choix = { tout: "Tout", pannes: "Pannes", deploiements: "Déploiements" };
    if (!barre.contains(document.activeElement) || document.activeElement.tagName !== "SELECT") barre.replaceChildren(
      el("div", { class: "groupe", role: "group", "aria-label": "Historique affiché" }, Object.entries(choix).map(([cle, nom]) => el("button", { "aria-pressed": filtre === cle, onclick: () => { filtre = cle; maj(); } }, nom))),
      el("select", { "aria-label": "Site", onchange: ev => { site = ev.target.value; ev.target.blur(); maj(); } }, el("option", { value: "" }, "Tous les sites"), d.plateformes.map(p => el("option", { value: p.id, selected: site === p.id }, p.nom))));
    const vus = passes.filter(a => filtre === "tout" || (filtre === "deploiements" ? a.cle.startsWith("version:") : a.cle.startsWith("panne:")));
    const parJour = Map.groupBy(vus, a => new Date(a.debut * 1000).toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" }));
    corps.replaceChildren(
      carte(`En cours (${ouverts.length})`, ouverts.length ? el("div", { class: "pile" }, ouverts.map(carteAlerte)) : vide("ok", "Aucun problème en cours", "Vous recevrez un e-mail si cela change.")),
      carte("Historique", vus.length ? [...parJour].map(([jour, liste]) => el("div", { class: "jour" }, el("h3", {}, jour), el("div", { class: "pile" }, liste.map(carteAlerte)))) : vide("inconnu", "Rien à afficher", "Aucun événement ne correspond sur 30 jours.")),
      ...(aide.length ? [carte("Conseils d'amélioration", el("div", { class: "pile" }, aide.map(carteAlerte)))] : []));
  };
}
