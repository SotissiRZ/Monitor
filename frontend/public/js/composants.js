// Morceaux d'interface communs à plusieurs pages.
import { envoyer } from "./api.js";
import { $, duree, el, heure, pastille, pct } from "./dom.js";
import { etat } from "./etat.js";
import { placerBulle } from "./graphique.js";
import { icone } from "./icones.js";

export const badge = (ton, texte) => el("span", { class: `badge ${ton}` }, el("i", {}), texte);
export const monogramme = p => el("span", { class: "mono", "aria-hidden": "true" }, p.nom.split(/\s+/).slice(0, 2).map(m => m[0]).join("").toUpperCase());
export const carte = (titre, contenu, classe = "", outils = null) =>
  el("section", { class: `carte ${classe}` }, titre && el("div", { class: "ligne" }, el("h2", {}, titre), outils), contenu);
export const vide = (ton, titre, texte) => el("div", { class: "vide" }, pastille(ton), el("strong", {}, titre), texte && el("span", { class: "doux" }, texte));
export const entete = (titre, sous, ...outils) => el("div", { class: "entete" }, el("div", {}, el("h1", {}, titre), sous && el("p", { class: "doux" }, sous)), el("div", { class: "groupe" }, outils));

export const indicateur = (nom, valeur, detail, ton = "", lien = null) => el(lien ? "a" : "div", { class: `indicateur ${ton}`, href: lien },
  el("span", { class: "nom" }, nom), el("b", {}, valeur), el("span", { class: "doux" }, detail));

// Une case par heure ou par jour : la forme se lit d'un coup d'œil, le chiffre exact au survol.
export function barreDispo(tranches, libelle, parJour) {
  const ton = v => v === null ? "" : v >= 99.9 ? "ok" : v >= 95 ? "moyenne" : "critique";
  const mesurees = tranches.filter(t => t.pct !== null);
  const texte = mesurees.length ? `${libelle} : au plus bas ${pct(Math.min(...mesurees.map(t => t.pct)))}` : `${libelle} : pas encore de mesure`;
  return el("div", { class: "dispo", role: "img", "aria-label": texte, onpointerleave: () => { $("bulle").hidden = true; } }, tranches.map(t => el("i", {
    class: ton(t.pct),
    onpointermove: ev => placerBulle(ev.clientX, ev.clientY, [
      `${parJour ? new Date(t.ts * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "long" }) : heure(t.ts, true)} : ${t.pct === null ? "pas de mesure" : pct(t.pct)}`]),
  })));
}

export function carteAlerte(a) {
  const fini = a.fin !== null, d = etat.donnees;
  return el("article", { class: `alerte ${fini ? "finie" : a.gravite}` }, pastille(fini ? "ok" : a.gravite), el("div", {},
    el("strong", {}, a.titre),
    el("p", { class: "doux" }, fini ? `Terminé · ${heure(a.debut, true)}${a.fin === a.debut ? "" : ` · a duré ${duree(a.fin - a.debut)}`}`
      : `${a.gravite === "info" ? "Conseil" : `Gravité ${a.gravite}`} · depuis ${duree(d.maintenant - a.debut)}${a.acquittee ? " · pris en charge" : ""}`),
    a.detail && el("p", {}, a.detail),
    !fini && a.action && el("p", { class: "action" }, el("b", {}, "À faire "), a.action)),
    !fini && a.gravite !== "info" && !a.acquittee && el("button", { title: "Arrête les rappels par e-mail", onclick: async () => {
      await envoyer("POST", `/api/alertes/${a.id}/acquitter`); etat.recharger();
    } }, "Je m'en occupe"));
}

export const lienExterne = url => el("a", { class: "externe", href: url, target: "_blank", rel: "noopener noreferrer" }, url.replace(/^https:\/\/|\/$/g, ""), icone("externe"));

let minuterie = 0;
export function annoncer(texte, ton = "ok") {
  const z = $("annonce");
  z.className = ton; z.replaceChildren(pastille(ton), texte); z.hidden = false;
  clearTimeout(minuterie); minuterie = setTimeout(() => { z.hidden = true; }, 6000);
}
