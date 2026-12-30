// Morceaux d'interface communs à plusieurs pages.
import { envoyer } from "./api.js";
import { $, duree, el, heure, pastille, pct } from "./dom.js";
import { etat, GRAVITES } from "./etat.js";
import { ouvrirFiche } from "./fiche.js";
import { placerBulle } from "./graphique.js";
import { icone } from "./icones.js";

// Champ de mot de passe avec un œil pour vérifier ce qu'on tape.
export function motDePasse(attrs) {
  const champ = el("input", { type: "password", required: "", maxlength: 200, ...attrs });
  const oeil = el("button", { type: "button", class: "oeil", onclick: () => { montrer(champ.type === "password"); champ.focus(); } });
  function montrer(visible) {
    champ.type = visible ? "text" : "password";
    const texte = visible ? "Cacher le mot de passe" : "Voir le mot de passe";
    oeil.replaceChildren(icone(visible ? "oeilBarre" : "oeil")); oeil.title = texte; oeil.setAttribute("aria-label", texte);
  }
  montrer(false);
  return el("div", { class: "secret" }, champ, oeil);
}

export const badge = (ton, texte) => el("span", { class: `badge ${ton}` }, el("i", {}), texte);
// Chaque site garde partout la couleur de sa courbe ; au-delà de huit, teinte neutre.
export const couleurSite = p => { const i = etat.donnees.plateformes.findIndex(x => x.id === p.id); return i >= 0 && i < 8 ? `var(--s${i + 1})` : "var(--axe)"; };
export const monogramme = p => el("span", { class: "mono", "aria-hidden": "true", style: { background: `color-mix(in srgb, ${couleurSite(p)} 16%, var(--carte))`, boxShadow: `inset 0 0 0 1px color-mix(in srgb, ${couleurSite(p)} 45%, var(--carte))` } }, p.nom.split(/\s+/).slice(0, 2).map(m => m[0]).join("").toUpperCase());
export const carte = (titre, contenu, classe = "", outils = null) =>
  el("section", { class: `carte ${classe}` }, titre && el("div", { class: "ligne" }, el("h2", {}, titre), outils), contenu);
export const vide = (ton, titre, texte) => el("div", { class: "vide" }, pastille(ton), el("strong", {}, titre), texte && el("span", { class: "doux" }, texte));
export const puceSite = p => el("a", { class: "puce", href: `#/site/${p.id}` }, el("i", { style: { background: couleurSite(p) } }), p.nom);
export const segments = (libelle, ...boutons) => el("div", { class: "segments", role: "group", "aria-label": libelle }, boutons);
export const entete = (titre, sous, ...outils) => el("div", { class: "entete fixe" }, el("div", {}, el("h1", {}, titre), sous && el("p", { class: "doux" }, sous)), el("div", { class: "groupe" }, outils));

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

const phrase = t => t[0].toUpperCase() + t.slice(1);
export function carteAlerte(a) {
  return el("article", { class: `alerte ${a.gravite}` }, pastille(a.gravite), el("div", {},
    el("strong", {}, a.titre),
    el("p", { class: "doux" }, `${GRAVITES[a.gravite]} · depuis ${duree(etat.donnees.maintenant - a.debut)}${a.acquittee ? " · pris en charge" : ""}`),
    a.detail && el("p", { class: "doux" }, phrase(a.detail)),
    a.action && el("p", { class: "correction" }, el("b", {}, "À faire "), a.action)),
    a.gravite !== "info" && !a.acquittee && el("button", { title: "Arrête les rappels par e-mail", onclick: async () => {
      await envoyer("POST", `/api/alertes/${a.id}/acquitter`); etat.recharger();
    } }, "Je m'en occupe"));
}

// Historique compact : l'heure, ce qui s'est passé, la durée.
export const ligneHistorique = a => el("li", {}, el("time", { class: "doux" }, heure(a.debut)), a.cle.startsWith("version:") ? el("span", { class: "pastille info" }, icone("envoi")) : pastille(a.gravite === "info" ? "info" : "ok"),
  el("div", {}, el("strong", {}, a.titre), a.detail && el("span", { class: "doux" }, phrase(a.detail))),
  a.fin > a.debut && el("span", { class: "duree" }, duree(a.fin - a.debut)));
export function historique(liste) {
  const parJour = Map.groupBy(liste, a => new Date(a.debut * 1000).toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" }));
  return [...parJour].map(([jour, l]) => el("div", { class: "jour" }, el("h3", {}, phrase(jour)), el("ul", { class: "journal" }, l.map(ligneHistorique))));
}

// Note sur 100 en anneau.
export const anneau = (n, ton) => el("div", { class: `anneau ${ton}`, role: "img", "aria-label": n === null ? "Note en attente" : `Note ${n} sur 100` },
  el("svg", { viewBox: "0 0 72 72" }, el("circle", { cx: 36, cy: 36, r: 31 }), n !== null && el("circle", { class: "arc", cx: 36, cy: 36, r: 31, pathLength: 100, "stroke-dasharray": `${n} 100` })),
  el("b", {}, n === null ? "—" : String(n)));

export const lienExterne = url => el("a", { class: "externe", href: url, target: "_blank", rel: "noopener noreferrer" }, url.replace(/^https:\/\/|\/$/g, ""), icone("externe"));

// Barres horizontales : comparer des quantités, valeur écrite à côté.
export function barres(lignes) {
  const max = Math.max(1, ...lignes.map(l => l[1]));
  return el("ul", { class: "barres" }, lignes.map(([nom, n, ton]) => el("li", {}, el("span", {}, nom), el("b", {}, n.toLocaleString("fr-FR")),
    el("i", { class: ton || "" }, el("i", { style: { width: `${100 * n / max}%` } })))));
}

// Colonnes par jour, du plus ancien au plus récent ; un jour absent vaut zéro.
// On part du premier jour relevé : avant, il n'y avait pas de mesure, ce n'est pas zéro.
export function colonnes(parJour, maximum, unite) {
  const premier = parJour.reduce((a, x) => x.jour < a ? x.jour : a, "9999"), age = parJour.length ? Math.round((Date.now() - new Date(`${premier}T12:00`)) / 864e5) + 1 : 7;
  const jours = Math.max(7, Math.min(maximum, age));
  const valeurs = new Map(parJour.map(x => [x.jour, x.n]));
  const cases = Array.from({ length: jours }, (_, i) => {
    const d = new Date(); d.setHours(12, 0, 0, 0); d.setDate(d.getDate() - (jours - 1 - i));
    return [d, valeurs.get(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`) || 0];
  });
  const max = Math.max(1, ...cases.map(c => c[1])), jour = d => d.toLocaleDateString("fr-FR", { day: "numeric", month: "short" });
  return el("div", { class: "histo" },
    el("div", { class: "ligne doux" }, el("span", {}, `Total ${cases.reduce((a, c) => a + c[1], 0).toLocaleString("fr-FR")}`), el("span", {}, `Maximum ${parJour.length ? max.toLocaleString("fr-FR") : 0} par jour`)),
    el("div", { class: "colonnes", role: "img", "aria-label": `${unite} par jour sur ${jours} jours, total ${cases.reduce((a, c) => a + c[1], 0)}`, onpointerleave: () => { $("bulle").hidden = true; } },
      cases.map(([d, n]) => el("span", { onpointermove: ev => placerBulle(ev.clientX, ev.clientY, [`${jour(d)} : ${n.toLocaleString("fr-FR")} ${unite}`]) }, el("i", { style: { height: `${100 * n / max}%` } })))),
    el("div", { class: "ligne doux" }, el("span", {}, jour(cases[0][0])), el("span", {}, "aujourd'hui")));
}

const boutons = (sites, texte) => el("div", { class: "groupe" }, sites.map(p => el("button", { class: sites.length > 1 ? null : "principal", onclick: () => ouvrirFiche(p) }, sites.length > 1 ? [el("i", { class: "rond", style: { background: couleurSite(p) } }), p.nom] : texte)));
const guide = (ico, titre, texte, etapes, sites, action) => el("div", { class: "guide" }, el("span", { class: "guide-ico" }, icone(ico)),
  el("div", {}, el("h3", {}, titre), el("p", { class: "doux" }, texte), el("ol", { class: "etapes" }, etapes.map(t => el("li", {}, el("span", {}, t)))),
    sites.length > 1 && el("p", { class: "doux" }, `Reste à brancher (${sites.length}) :`), boutons(sites, action)));

export const copier = texte => el("button", { type: "button", onclick: async () => { try { await navigator.clipboard.writeText(texte); annoncer("Copié."); } catch { annoncer("Sélectionnez le texte pour le copier.", "info"); } } }, "Copier");
export const codeMesure = p => `<script defer src="${etat.donnees.adresse_publique || location.origin}/m.js" data-site="${p.id}"></script>`;

// Fonctionne chez tous les hébergeurs : une ligne à coller sur le site.
export const mesurerVisites = p => el("div", { class: "guide" }, el("span", { class: "guide-ico" }, icone("audience")), el("div", {}, el("h3", {}, "Comptez vos visiteurs"),
  el("p", { class: "doux" }, "Visiteurs, pages les plus vues, provenance et type d'appareil. Quel que soit l'hébergeur de votre site, sans cookie."),
  el("ol", { class: "etapes" },
    el("li", {}, el("span", {}, "Copiez cette ligne :", el("div", { class: "a-copier" }, el("code", {}, codeMesure(p)), copier(codeMesure(p))))),
    el("li", {}, el("span", {}, "Collez-la dans l'en-tête de toutes les pages (partie « head »). WordPress, Shopify, Wix et les autres outils ont une case « code personnalisé » pour cela.")),
    el("li", {}, el("span", {}, "Ouvrez votre site : la première visite s'affiche ici dans la minute."))),
  !etat.donnees.adresse_publique && el("p", { class: "correction" }, el("b", {}, "À savoir "), "Monitor tourne encore sur un ordinateur : vos visiteurs ne peuvent pas le joindre. Collez ce code une fois Monitor en ligne."),
  el("p", { class: "doux" }, "Pour votre développeur : si le site a une politique CSP, autorisez l'adresse de Monitor dans script-src et connect-src.")));

export const brancherUtilisateurs = (...sites) => guide("audience", "Compter vos utilisateurs", "Comptes, inscriptions et connexions. Ils viennent d'un connecteur installé sur le site. Des nombres seulement, jamais de noms ni d'e-mails.",
  ["Déployez le site avec le connecteur (dossier connecteurs/django).", ["Ajoutez au backend du site une clé d'au moins 32 caractères, sous le nom ", el("code", {}, "MONITOR_CLE"), "."], "Saisissez l'adresse et la même clé dans les options du site."], sites, "Saisir l'adresse et la clé");

let minuterie = 0;
export function annoncer(texte, ton = "ok") {
  const z = $("annonce");
  z.className = ton; z.replaceChildren(pastille(ton), texte); z.hidden = false;
  clearTimeout(minuterie); minuterie = setTimeout(() => { z.hidden = true; }, 6000);
}
