// Morceaux d'interface communs à plusieurs pages.
import { envoyer } from "./api.js";
import { $, duree, el, heure, pastille, pct } from "./dom.js";
import { etat } from "./etat.js";
import { ouvrirFiche } from "./fiche.js";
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

// Barres horizontales : comparer des quantités, valeur écrite à côté.
export function barres(lignes) {
  const max = Math.max(1, ...lignes.map(l => l[1]));
  return el("ul", { class: "barres" }, lignes.map(([nom, n, ton]) => el("li", {}, el("span", {}, nom), el("b", {}, n.toLocaleString("fr-FR")),
    el("i", { class: ton || "", style: { width: `${100 * n / max}%` } }))));
}

// Colonnes par jour, du plus ancien au plus récent ; un jour absent vaut zéro.
export function colonnes(parJour, jours, unite) {
  const valeurs = new Map(parJour.map(x => [x.jour, x.n]));
  const cases = Array.from({ length: jours }, (_, i) => {
    const d = new Date(); d.setHours(12, 0, 0, 0); d.setDate(d.getDate() - (jours - 1 - i));
    return [d, valeurs.get(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`) || 0];
  });
  const max = Math.max(1, ...cases.map(c => c[1])), jour = d => d.toLocaleDateString("fr-FR", { day: "numeric", month: "short" });
  return el("div", { class: "histo" },
    el("div", { class: "doux" }, `Maximum : ${max === 1 && !parJour.length ? 0 : max.toLocaleString("fr-FR")}`),
    el("div", { class: "colonnes", role: "img", "aria-label": `${unite} par jour sur ${jours} jours, total ${cases.reduce((a, c) => a + c[1], 0)}`, onpointerleave: () => { $("bulle").hidden = true; } },
      cases.map(([d, n]) => el("span", { onpointermove: ev => placerBulle(ev.clientX, ev.clientY, [`${jour(d)} : ${n.toLocaleString("fr-FR")} ${unite}`]) }, el("i", { style: { height: `${100 * n / max}%` } })))),
    el("div", { class: "ligne doux" }, el("span", {}, jour(cases[0][0])), el("span", {}, "aujourd'hui")));
}

const boutons = (sites, texte) => el("div", { class: "groupe" }, sites.map(p => el("button", { class: "principal", onclick: () => ouvrirFiche(p) }, sites.length > 1 ? p.nom : texte)));

export const brancherTrafic = (...sites) => el("div", { class: "vide" }, icone("pouls"), el("strong", {}, "Trafic non branché"),
  el("span", { class: "doux" }, "Le jeton de projet Railway donne les visiteurs, les pages vues, les erreurs, les ressources et les attaques."),
  el("ol", { class: "etapes" }, el("li", {}, "Dans Railway, ouvrez le projet du site."), el("li", {}, "Settings, puis Tokens : créez un jeton pour l'environnement production."), el("li", {}, "Collez-le ici, dans Options.")),
  boutons(sites, "Ajouter le jeton"));

export const brancherUtilisateurs = (...sites) => el("div", { class: "vide" }, icone("audience"), el("strong", {}, "Utilisateurs non branchés"),
  el("span", { class: "doux" }, "Le jeton Railway ne donne que le trafic. Les comptes viennent d'un connecteur installé sur le site. Il transmet des nombres, jamais de noms ni d'e-mails."),
  el("ol", { class: "etapes" }, el("li", {}, "Déployez le site avec le connecteur (connecteurs/django)."), el("li", {}, "Inventez une clé d'au moins 32 caractères et ajoutez-la au backend du site, sous le nom MONITOR_CLE."), el("li", {}, "Saisissez l'adresse et la même clé ici, dans Options.")),
  boutons(sites, "Saisir l'adresse et la clé"));

let minuterie = 0;
export function annoncer(texte, ton = "ok") {
  const z = $("annonce");
  z.className = ton; z.replaceChildren(pastille(ton), texte); z.hidden = false;
  clearTimeout(minuterie); minuterie = setTimeout(() => { z.hidden = true; }, 6000);
}
