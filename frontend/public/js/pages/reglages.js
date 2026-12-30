import { envoyer } from "../api.js";
import { annoncer, badge, carte, entete, monogramme } from "../composants.js";
import { el, pluriel } from "../dom.js";
import { administration, courriels, etat, GRAVITES } from "../etat.js";
import { ouvrirFiche } from "../fiche.js";
import { icone } from "../icones.js";

const SEUILS = [
  ["Votre site ne répond plus", s => `${s.echecs_avant_alerte} vérifications ratées de suite, soit ${s.echecs_avant_alerte} minutes`, "critique"],
  ["Le certificat du cadenas n'est pas renouvelé", s => `${s.certificat_jours} jours avant la fin`, "haute"],
  ["Votre site est lent", s => `Plus de ${s.lenteur_ms / 1000} secondes pour répondre, ou ${s.lenteur_facteur} fois plus que d'habitude`.replaceAll(".", ","), "moyenne"],
  ["Votre nom de domaine expire", s => `${s.domaine_jours} jours avant la fin`, "moyenne"],
];
const SEUILS_VENTES = [
  ["Vos clients n'arrivent plus à payer", () => "Trop d'essais sans succès d'affilée, comparé à d'habitude", "critique"],
  ["Plus aucun paiement n'arrive", s => `Silence à des heures où il y a toujours eu au moins ${s.paiements_habituels} paiements, 4 semaines de suite`, "moyenne"],
];
const SEUILS_TRAFIC = [
  ["Quelqu'un essaie de forcer des comptes", s => `${s.echecs_connexion_ip} connexions ratées depuis une adresse en 15 min`, "haute"],
  ["Des visiteurs voient des erreurs", s => `${s.erreurs_5xx_pct} % des pages en 10 min`, "haute"],
  ["Le serveur est presque plein", s => `${s.ressource_pct} % de sa puissance, de sa mémoire ou de son espace`, "haute"],
  ["Un afflux inhabituel arrive sur le site", s => `${s.reseau_facteur} fois le record de la semaine, et au moins ${s.demandes_15min.toLocaleString("fr-FR")} demandes ou ${s.reseau_mo} Mo en 15 min`, "haute"],
  ["Beaucoup de données sortent du site", s => `${s.reseau_facteur} fois le record de la semaine, et au moins ${s.reseau_mo} Mo en 15 min`, "haute"],
  ["Le serveur se comporte comme un serveur piraté", () => "Dès que Monitor le repère", "haute"],
  ["La base de données est accessible depuis Internet", () => "Dès que Monitor le repère", "moyenne"],
  ["Un robot cherche des failles", s => `${s.scans_ip} adresses sensibles essayées en 15 min`, "moyenne"],
];

// Les noms de variables et de fichiers ressortent du texte.
const code = t => t.split(/([A-Z]+(?:_[A-Z]+)+|\S+\.(?:yml|md))/).map((x, i) => i % 2 ? el("code", {}, x) : x);
const LIBELLES = { ok: "Prêt", info: "Facultatif", critique: "À faire" };

export function monter(z) {
  const prevenir = el("div", { class: "large" }), service = el("div", {}), sites = el("div", {}), quand = el("div", {});
  const tester = el("button", { onclick: async () => {
    tester.disabled = true;
    try { await envoyer("POST", "/api/test-alerte"); annoncer("E-mail d'essai envoyé. Regardez aussi dans les indésirables."); } catch (e) { annoncer(e.message, "critique"); }
    tester.disabled = false; etat.recharger();
  } }, icone("courrier"), "Envoyer un essai");
  const recevoir = el("input", { type: "checkbox", onchange: async () => {
    try { await envoyer("PUT", "/api/compte", { alertes: recevoir.checked }); annoncer(recevoir.checked ? "Vous recevrez les alertes." : "Vous ne recevrez plus d'e-mails d'alerte."); }
    catch (e) { recevoir.checked = !recevoir.checked; annoncer(e.message, "critique"); }
    etat.recharger();
  } });
  const confirmer = el("button", { class: "principal", onclick: async () => {
    try { await envoyer("POST", "/api/comptes/lien", { email: etat.donnees.compte.email }); annoncer("Lien envoyé. Il vous fera choisir un mot de passe."); } catch (e) { annoncer(e.message, "critique"); }
  } }, "Confirmer mon adresse");

  z.replaceChildren(entete("Réglages", "Vos alertes et vos sites."), el("div", { class: "grille" }, prevenir, sites, quand, service));

  return function maj() {
    const d = etat.donnees, c = courriels();
    if (document.activeElement !== recevoir) recevoir.checked = Boolean(d.compte.alertes);
    tester.hidden = !d.email || !d.compte.verifie;
    prevenir.replaceChildren(carte("Me prévenir par e-mail", el("div", { class: "pile" }, el("p", {}, c.texte), !d.compte.verifie && d.email && el("div", {}, confirmer),
      el("label", { class: "case" }, recevoir, "Recevoir un e-mail en cas de problème")), "", el("div", { class: "groupe" }, badge(c.ton, c.court), tester)));
    sites.replaceChildren(carte(`Mes sites (${d.plateformes.length} sur ${d.sites_max})`, d.plateformes.length ? el("ul", { class: "liste-sites" }, d.plateformes.map(p => el("li", {}, el("span", { class: "identite" }, monogramme(p), el("span", {}, el("strong", {}, p.nom), el("span", { class: "doux" }, p.url.replace(/^https:\/\/|\/$/g, "")))),
      el("button", { "aria-label": `Modifier ${p.nom}`, onclick: () => ouvrirFiche(p) }, icone("crayon"), "Modifier")))) : el("p", { class: "doux" }, "Aucun site pour l'instant."), "", el("button", { onclick: () => ouvrirFiche(null) }, icone("plus"), "Ajouter")));
    quand.replaceChildren(carte("Quand êtes-vous prévenu ?", el("table", { class: "seuils" }, el("thead", {}, el("tr", {}, ["Situation", "À partir de", "Importance"].map((t, i) => el("th", { scope: "col", class: i === 2 ? "n" : null }, t)))),
      el("tbody", {}, [...SEUILS, ...(d.plateformes.some(p => p.stats?.paiements) ? SEUILS_VENTES : []), ...(d.plateformes.some(p => p.railway) ? SEUILS_TRAFIC : [])].map(([nom, f, g]) => el("tr", {}, el("td", {}, nom), el("td", {}, f(d.seuils)), el("td", { class: "n" }, badge(g, GRAVITES[g]))))))));
    service.className = "large";
    service.replaceChildren(...(d.service ? [carte("Administration du service", [el("p", { class: "doux" }, `Visible par vous seul. ${pluriel(d.service.comptes, "compte")}, ${pluriel(d.service.sites, "site")} au total.`),
      el("ul", { class: "branchements" }, administration().map(b => el("li", {}, el("span", { class: "ico-carre" }, icone(b.icone)), el("div", {}, el("strong", {}, b.nom), el("span", { class: "doux" }, code(b.texte))), badge(b.ton, LIBELLES[b.ton]))))])] : []));
  };
}
