import { envoyer } from "../api.js";
import { annoncer, badge, carte, entete, monogramme, motDePasse } from "../composants.js";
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
  ["Un robot cherche des failles", s => `${s.scans_ip} adresses sensibles essayées en 15 min`, "moyenne"],
];

// Les noms de variables et de fichiers ressortent du texte.
const code = t => t.split(/([A-Z]+(?:_[A-Z]+)+|\S+\.(?:yml|md))/).map((x, i) => i % 2 ? el("code", {}, x) : x);
const LIBELLES = { ok: "Prêt", info: "Facultatif", critique: "À faire" };

// Petit formulaire de la rubrique « Mon compte ».
function formulaire(titre, champs, bouton, action, danger) {
  const erreur = el("p", { class: "erreur", role: "alert" }), valider = el("button", { class: danger ? "danger" : null }, bouton);
  const f = el("form", { class: "champs", onsubmit: async ev => {
    ev.preventDefault(); valider.disabled = true; erreur.textContent = "";
    try { await action(...[...f.querySelectorAll("input")].map(i => i.value)); f.querySelectorAll(".secret input").forEach(i => { i.value = ""; }); } catch (e) { erreur.textContent = e.message; }
    valider.disabled = false;
  } }, champs.map(([nom, complet, valeur], i) => { const id = `${complet}-${danger ? "suppr" : "compte"}-${i}`;
    return el("div", {}, el("label", { for: id }, nom), valeur === undefined ? motDePasse({ id, autocomplete: complet }) : el("input", { id, required: "", maxlength: 60, autocomplete: complet, value: valeur })); }), erreur, valider);
  return el("details", {}, el("summary", {}, titre), f);
}

export function monter(z) {
  const prevenir = el("div", {}), service = el("div", {}), sites = el("div", {}), quand = el("div", {}), adresse = el("p", {});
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

  // Ce bloc garde sa saisie : il n'est pas redessiné toutes les 30 secondes.
  const { prenom, nom } = etat.donnees.compte;
  const compte = carte("Mon compte", [adresse,
    formulaire(nom ? "Modifier mon nom" : "Ajouter mon nom", [["Prénom", "given-name", prenom], ["Nom", "family-name", nom]], "Enregistrer", async (p, n) => {
      await envoyer("PUT", "/api/compte", { prenom: p, nom: n }); annoncer("Nom enregistré."); etat.recharger();
    }),
    formulaire("Changer de mot de passe", [["Mot de passe actuel", "current-password"], ["Nouveau mot de passe (10 caractères au moins)", "new-password"], ["Confirmez le nouveau mot de passe", "new-password"]], "Changer", async (actuel, nouveau, confirme) => {
      if (nouveau !== confirme) throw new Error("Les deux nouveaux mots de passe sont différents.");
      await envoyer("POST", "/api/compte/mot-de-passe", { actuel, nouveau }); annoncer("Mot de passe changé. Vos autres appareils sont déconnectés.");
    }),
    !etat.donnees.compte.admin && formulaire("Supprimer mon compte", [["Mot de passe actuel, pour confirmer", "current-password"]], "Tout supprimer définitivement", async mdp => {
      await envoyer("POST", "/api/compte/supprimer", { mot_de_passe: mdp }); location.hash = "#/"; location.reload();
    }, true)]);
  z.replaceChildren(entete("Réglages", "Vos alertes, vos sites et votre compte."), el("div", { class: "grille" }, prevenir, compte, sites, quand, service));

  return function maj() {
    const d = etat.donnees, c = courriels();
    adresse.replaceChildren(...(d.compte.nom ? [el("b", {}, `${d.compte.prenom} ${d.compte.nom}`), el("br"), d.compte.email] : ["Connecté avec ", el("b", {}, d.compte.email)]));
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
