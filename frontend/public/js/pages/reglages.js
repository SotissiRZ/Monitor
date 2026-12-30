import { envoyer } from "../api.js";
import { annoncer, badge, carte, entete, monogramme } from "../composants.js";
import { el } from "../dom.js";
import { branchements, etat } from "../etat.js";
import { ouvrirFiche } from "../fiche.js";
import { icone } from "../icones.js";

const SEUILS = [
  ["Site ou API en panne", s => `${s.echecs_avant_alerte} contrôles ratés de suite`, "critique"],
  ["Attaque sur les comptes", s => `${s.echecs_connexion_total} échecs de connexion en 15 min`, "critique"],
  ["Hausse des erreurs serveur", s => `${s.erreurs_5xx_pct} % des requêtes en 10 min`, "haute"],
  ["Processeur, mémoire ou disque", s => `${s.ressource_pct} %`, "haute"],
  ["Échecs de connexion répétés", s => `${s.echecs_connexion_ip} par adresse en 15 min`, "haute"],
  ["Certificat non renouvelé", s => `${s.certificat_jours} jours avant l'échéance`, "haute"],
  ["Lenteur", s => `${s.lenteur_ms / 1000} s, ou ${s.lenteur_facteur} fois la normale`.replaceAll(".", ","), "moyenne"],
  ["Recherche de failles", s => `${s.scans_ip} chemins sensibles en 15 min`, "moyenne"],
  ["Domaine à renouveler", s => `${s.domaine_jours} jours avant l'échéance`, "moyenne"],
];

export function monter(z) {
  const corps = el("div", { class: "grille" });
  const tester = el("button", { onclick: async () => {
    tester.disabled = true;
    try { await envoyer("POST", "/api/test-alerte"); annoncer("E-mail de test envoyé. Vérifiez aussi les indésirables."); }
    catch (e) { annoncer(e.message, "critique"); }
    tester.disabled = false;
    etat.recharger();
  } }, icone("courrier"), "Tester les alertes");
  z.replaceChildren(entete("Réglages", "Connexions, sites surveillés et seuils d'alerte.", tester), corps);
  const libelles = { ok: "Prêt", info: "Facultatif", critique: "À faire" };
  return function maj() {
    const d = etat.donnees;
    corps.replaceChildren(
      carte("Connexions", el("ul", { class: "controles" }, branchements().map(b => el("li", {}, badge(b.ton, libelles[b.ton]), el("div", {}, el("strong", {}, b.nom), el("span", { class: "doux" }, b.texte)))))),
      carte("Sites surveillés", el("ul", { class: "liste-sites" }, d.plateformes.map(p => el("li", {}, el("span", { class: "identite" }, monogramme(p), el("span", {}, el("strong", {}, p.nom), el("span", { class: "doux" }, [p.reglages.api ? "site et API" : "site seul", p.railway ? "Railway branché" : null].filter(Boolean).join(" · ")))),
        el("button", { "aria-label": `Modifier ${p.nom}`, onclick: () => ouvrirFiche(p) }, icone("crayon"), "Modifier")))), "", el("button", { onclick: () => ouvrirFiche(null) }, icone("plus"), "Ajouter")),
      carte("Seuils d'alerte", [el("table", {}, el("tbody", {}, SEUILS.map(([nom, f, g]) => el("tr", {}, el("td", {}, nom), el("td", {}, f(d.seuils)), el("td", { class: "n" }, badge(g, g[0].toUpperCase() + g.slice(1))))))),
        el("p", { class: "doux" }, "Modifiables dans backend/plateformes.yml, puis relancer le backend.")], "large"));
  };
}
