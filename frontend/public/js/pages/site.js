import { api } from "../api.js";
import { badge, barreDispo, barres, brancherUtilisateurs, carte, carteAlerte, colonnes, etatCloudflare, historique, indicateur, lienExterne, mesurerVisites, monogramme, nomPays, vide } from "../composants.js";
import { barreCourbes, heuresAffichees, ouvrirCourbes, rafraichirDirect } from "../courbes.js";
import { duree, el, ms, pastille, pct, pluriel, tableau } from "../dom.js";
import { cible, etat, reelles, situation } from "../etat.js";
import { ouvrirFiche } from "../fiche.js";
import { icone } from "../icones.js";
import { monterAnalyse } from "./analyse.js";
import { ficheSecurite, preuve, tonNote } from "./securite.js";
import { monterSuivis } from "./suivis.js";

const ONGLETS = { performances: "Fonctionnement", analyse: "Analyse", suivis: "Pages et tâches", trafic: "Visiteurs", securite: "Sécurité", incidents: "Incidents" };
const nombre = v => v === null || v === undefined ? "—" : Math.round(v).toLocaleString("fr-FR");

function utilisateurs(p) {
  const r = p.stats, erreur = p.source_stats?.erreur;
  if (!p.reglages.stats) return etat.donnees.compte.admin ? [carte(null, brancherUtilisateurs(p), "large")] : [];
  if (!r) return [carte("Utilisateurs", erreur ? vide("critique", "Connecteur injoignable", erreur) : vide("inconnu", "Première lecture en cours", "Résultats dans quelques minutes."), "large")];
  const { total, inscrits: i, connectes: c } = r.utilisateurs;
  const lignes = [["Inscriptions", i], ["Connexions", c], ...r.activite.map(a => [a.nom, a])].filter(l => l[1]);
  return [
    carte("Utilisateurs", [el("p", { class: "grand" }, el("b", {}, nombre(total)), el("span", { class: "doux" }, " comptes")),
      erreur && el("p", { class: "doux" }, `Dernière lecture en échec, chiffres précédents affichés : ${erreur}.`),
      tableau(["", "24 h", "7 jours", "30 jours", "Total"], lignes.map(([nom, v]) => [nom, nombre(v.h24), nombre(v.j7), nombre(v.j30), nombre(v.total)])),
      !c && el("p", { class: "doux" }, "Connexions non enregistrées par le site : voir le README du connecteur.")]),
    carte("Inscriptions par jour", colonnes(r.utilisateurs.par_jour, 30, "inscriptions"))];
}

// Ventes en ligne : le dernier paiement réussi, et ce qui s'est passé depuis.
function paiements(p) {
  const v = p.stats?.paiements;
  if (!v) return [];
  const bas = Math.min(...v.semaines), haut = Math.max(...v.semaines), n = v.clients_sans_succes;
  return [carte("Paiements", [
    el("p", { class: "grand" }, el("b", {}, `Il y a ${duree(Date.now() / 1000 - v.dernier)}`), el("span", { class: "doux" }, " dernier paiement réussi")),
    tableau(["", "24 h", "7 jours", "30 jours"], [["Paiements réussis", nombre(v.h24), nombre(v.j7), nombre(v.j30)]]),
    el("p", { class: "doux" }, `${n ? `Depuis, ${pluriel(n, "client a essayé", "clients ont essayé")} sans succès. ` : ""}${haut ? `Aux mêmes heures, les 4 dernières semaines : ${bas === haut ? bas : `de ${bas} à ${haut}`} paiements.` : "Il est normal d'avoir peu de ventes à ces heures."}`)], "large")];
}

function trafic(p, d, domaine) {
  const total = Object.values(d.codes).reduce((a, b) => a + b, 0), n = c => d.codes[c] || 0;
  const cf = p.cloudflare && carte(null, etatCloudflare(p), "large");
  if (!p.visites) return [cf || carte(null, mesurerVisites(p, domaine), "large"), ...utilisateurs(p)];
  const demi = [
    carte("Visiteurs par jour (estimation)", d.visiteurs.length ? colonnes(d.visiteurs, 30, "visiteurs") : vide("inconnu", "Aucun visiteur relevé")),
    Object.keys(d.pays).length > 0 && carte("Pays d'où viennent les demandes", barres(Object.entries(d.pays).map(([c, v]) => [nomPays(c), v]))),
    d.menaces.some(m => m.n) && carte("Menaces bloquées par jour", colonnes(d.menaces, 30, "menaces")),
    p.visites !== "cloudflare" && carte("Pages les plus vues", d.pages.length ? barres(d.pages.map(v => [v.chemin, v.n])) : vide("inconnu", "Aucune page relevée")),
    d.sources.length > 0 && carte("D'où viennent-ils ?", barres(d.sources.map(v => [v.nom, v.n]))),
    d.appareils.length > 0 && carte("Sur quel appareil ?", barres(d.appareils.map(v => [v.nom, v.n])))].filter(Boolean);
  if (demi.length % 2) demi.at(-1).classList.add("large"); // pas de vide à droite
  return [
    ...(p.reglages.stats ? utilisateurs(p) : []),
    ...demi,
    cf || !p.mesure && carte(null, mesurerVisites(p, domaine), "large"),
    p.railway && carte("Ce que reçoivent les visiteurs", total ? [barres([["Page affichée", n("2xx")], ["Envoyé vers une autre page", n("3xx")], ["Page introuvable ou refusée", n("4xx")], ["Panne du serveur", n("5xx"), "critique"]]),
      el("p", { class: "doux" }, `95 % des visiteurs attendent moins de ${ms(d.p95)}.${d.services.tronque ? " Trafic élevé : chiffres partiels." : ""}`)] : vide("inconnu", "Aucune visite relevée"), "large"),
    ...(p.reglages.stats ? [] : utilisateurs(p))];
}

function securite(p, d) {
  return [
    carte("Protection du site", ficheSecurite(p), "large"),
    !p.preuve && carte(null, preuve(p), "large"),
    p.railway && d.attaques.length > 0 && carte("Tentatives suspectes par jour", [colonnes(d.attaques, 30, "tentatives"),
      el("p", { class: "doux" }, "Des robots qui cherchent des failles, et des connexions ratées. C'est courant : l'important est que rien ne soit exposé.")], "large"),
    p.railway && carte("Attaques des 15 dernières minutes", p.attaques === null ? vide("inconnu", "Lecture impossible", p.source?.erreur || "Première lecture en cours.") : d.suspects.length
      ? tableau(["Adresse", "Type", "Exemple", "Nombre"], d.suspects.map(v => [v.ip, v.genre === "scan" ? "Recherche de failles" : "Connexion ratée", v.exemple, v.n]), 3)
      : vide("ok", "Rien de suspect", "Ni attaque sur les connexions, ni recherche de failles."), "large")];
}

function incidents(p) {
  const ouverts = reelles(p.id), passes = etat.donnees.journal.filter(a => a.plateforme === p.id);
  return [ouverts.length ? carte(`En cours (${ouverts.length})`, el("div", { class: "pile" }, ouverts.map(carteAlerte)), "large")
    : el("section", { class: "carte calme large" }, pastille("ok"), el("div", {}, el("h2", {}, "Aucun problème en cours"), el("p", { class: "doux" }, "Votre site répond normalement."))),
  carte("Historique sur 30 jours", passes.length ? historique(passes) : vide("inconnu", "Rien à afficher", "Les pannes apparaîtront ici."), "large")];
}

export function monter(z, pid, onglet = "performances") {
  const trouver = () => etat.donnees.plateformes.find(p => p.id === pid);
  if (!trouver()) { z.replaceChildren(vide("inconnu", "Ce site n'existe plus", "Choisissez-en un autre dans le menu.")); return () => {}; }
  const onglets = Object.entries(ONGLETS);
  if (!ONGLETS[onglet]) onglet = "performances";
  const tete = el("div", { class: "entete" }), chiffres = el("div", { class: "indicateurs" }), alertes = el("div", { class: "pile" }), corps = el("div", {}), jours = el("div", {}), ventes = el("div", {});
  z.replaceChildren(el("div", { class: "fixe avec-onglets" }, tete,
    el("nav", { class: "onglets", "aria-label": "Rubriques du site" }, onglets.map(([cle, nom]) => el("a", { href: `#/site/${pid}/${cle}`, "aria-current": cle === onglet ? "page" : null }, nom)))), chiffres, alertes, corps);

  let domaine = null;
  async function charger() {
    if (onglet === "trafic" && !domaine) domaine = await api(`/api/plateformes/${pid}/domaine`).catch(() => null);
    const d = await api(`/api/plateformes/${pid}?heures=${onglet === "performances" ? heuresAffichees() : 720}`), p = trouver();
    if (!p || !corps.isConnected) return;
    // Ne pas effacer une clé en cours de saisie ni refermer ce qui est ouvert.
    if ([...corps.querySelectorAll("input")].some(i => i.value) || corps.querySelector("details[open]")) return;
    if (onglet === "trafic") corps.replaceChildren(el("div", { class: "grille" }, trafic(p, d, domaine)));
    else if (onglet === "securite") corps.replaceChildren(el("div", { class: "grille" }, securite(p, d)));
    else if (onglet === "performances") jours.replaceChildren(carte("En ligne sur 30 jours", el("div", { class: "pile" }, Object.entries(d.jours).map(([g, t]) => {
      const nom = { site: "Site", api: "Serveur" }[g];
      return el("div", { class: "rangee-dispo" }, el("strong", {}, nom), barreDispo(t, `${nom}, 30 jours`, true), el("span", {}, pct(cible(p, g)?.j30.pct)));
    }))));
  }

  chiffres.hidden = onglet === "analyse";   // l'analyse a ses propres chiffres
  const majAnalyse = onglet === "analyse" && monterAnalyse(corps, pid, trouver);
  const majSuivis = onglet === "suivis" && monterSuivis(corps, pid);
  if (onglet === "performances") {
    const graphes = el("div", { class: "grille courbes" });
    corps.append(ventes, jours, barreCourbes(() => {}), graphes);
    ouvrirCourbes(graphes, pid);
  }

  return function maj(premiere) {
    const p = trouver();
    if (!p) { location.hash = "#/"; return; }
    const [ton, texte] = situation(p), s = cible(p, "site"), a = cible(p, "api");
    tete.replaceChildren(el("div", { class: "identite" }, monogramme(p), el("h1", {}, p.nom), lienExterne(p.url), badge(ton, texte)),
      el("div", { class: "groupe" }, el("a", { class: "bouton", href: `#/rapport/${pid}` }, icone("telecharger"), "Rapport"), el("button", { onclick: () => ouvrirFiche(trouver()) }, icone("crayon"), "Modifier")));
    chiffres.replaceChildren(...[
      ...[["Vitesse du site", s], ["Vitesse du serveur", a]].filter(x => x[1]).map(([nom, c]) => indicateur(nom, ms(c.dernier?.ok ? c.dernier.ms : null), c.dernier?.ok === 0 ? c.dernier.detail : "pour répondre", c.dernier?.ok === 0 ? "critique" : "")),
      indicateur("En ligne sur 24 h", pct(s.h24.pct), "du temps"),
      ...(p.stats ? [indicateur("Utilisateurs", nombre(p.stats.utilisateurs.total), "comptes", "", `#/site/${pid}/trafic`)] : []),
      ...(p.visites ? [indicateur("Visiteurs", nombre(p.visiteurs), "aujourd'hui", "", `#/site/${pid}/trafic`)] : []),
      ...[["Certificat du cadenas", p.certificat, 14], ["Nom de domaine", p.domaine, 30]].filter(x => x[1] !== null).map(([nom, j, seuil]) => indicateur(nom, `${j} j`, "avant renouvellement", j <= seuil ? "haute" : "")),
      p.date_a_saisir && !p.echeance && indicateur("Nom de domaine", "—", "date à renseigner", "", `#/site/${pid}/suivis`),
      indicateur("Sécurité", p.securite.note === null ? "—" : `${p.securite.note}/100`, "note de protection", tonNote(p.securite.note), `#/site/${pid}/securite`)].filter(Boolean));
    ventes.replaceChildren(...paiements(p));
    alertes.replaceChildren(...(onglet === "incidents" ? [] : reelles(pid).map(carteAlerte)));
    if (majAnalyse) majAnalyse(premiere);
    else if (majSuivis) majSuivis(p);
    else if (onglet === "incidents") corps.replaceChildren(el("div", { class: "grille" }, incidents(p)));
    else charger().catch(() => {});   // le menu signale déjà une perte de connexion
    if (!premiere && onglet === "performances") rafraichirDirect();
  };
}
