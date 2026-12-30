import { api } from "../api.js";
import { badge, barreDispo, barres, brancherTrafic, brancherUtilisateurs, carte, carteAlerte, colonnes, indicateur, lienExterne, monogramme, vide } from "../composants.js";
import { barreCourbes, heuresAffichees, ouvrirCourbes, rafraichirDirect } from "../courbes.js";
import { el, ms, pct, tableau } from "../dom.js";
import { cible, etat, reelles, situation } from "../etat.js";
import { ouvrirFiche } from "../fiche.js";
import { icone } from "../icones.js";
import { ficheSecurite, tonNote } from "./securite.js";

const ONGLETS = { performances: "Performances", trafic: "Utilisateurs et trafic", securite: "Sécurité", incidents: "Incidents" };
const nombre = v => v === null || v === undefined ? "—" : Math.round(v).toLocaleString("fr-FR");

function utilisateurs(p) {
  const r = p.stats, erreur = p.source_stats?.erreur;
  if (!p.reglages.stats) return [carte("Utilisateurs", brancherUtilisateurs(p), "large")];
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

function trafic(p, d) {
  const total = Object.values(d.codes).reduce((a, b) => a + b, 0), n = c => d.codes[c] || 0;
  if (!p.railway) return [...utilisateurs(p), carte("Trafic", brancherTrafic(p), "large")];
  return [
    ...utilisateurs(p),
    carte("Visiteurs par jour (estimation)", d.visiteurs.length ? colonnes(d.visiteurs, 30, "visiteurs") : vide("inconnu", "Aucun visiteur relevé")),
    carte("Pages les plus vues", d.pages.length ? barres(d.pages.map(v => [v.chemin, v.n])) : vide("inconnu", "Aucune page relevée")),
    carte("Réponses du serveur", total ? [barres([["Réussies (2xx)", n("2xx")], ["Redirections (3xx)", n("3xx")], ["Refusées ou introuvables (4xx)", n("4xx")], ["Erreurs serveur (5xx)", n("5xx"), "critique"]]),
      el("p", { class: "doux" }, `95 % des requêtes récentes en moins de ${ms(d.p95)}.${d.services.tronque ? " Trafic élevé : chiffres partiels." : ""}`)] : vide("inconnu", "Aucune requête relevée"), "large")];
}

function securite(p, d) {
  return [
    carte("Audit de sécurité", ficheSecurite(p), "large"),
    p.railway && d.attaques.length > 0 && carte("Tentatives suspectes par jour", [colonnes(d.attaques, 30, "tentatives"),
      el("p", { class: "doux" }, "Robots qui cherchent des fichiers ou des pages vulnérables, et échecs de connexion. C'est courant : l'important est que l'audit ne trouve rien d'exposé.")], "large"),
    carte("Attaques en cours (15 dernières minutes)", !p.railway ? brancherTrafic(p) : p.attaques === null ? vide("inconnu", "Lecture du trafic impossible", p.source?.erreur || "Première lecture en cours.") : d.suspects.length
      ? tableau(["Adresse", "Type", "Exemple", "Nombre"], d.suspects.map(v => [v.ip, v.genre === "scan" ? "Recherche de failles" : "Échec de connexion", v.exemple, v.n]))
      : vide("ok", "Rien de suspect", "Ni attaque sur les connexions, ni recherche de failles."), "large")];
}

function incidents(p) {
  const liste = [...reelles(p.id), ...etat.donnees.journal.filter(a => a.plateforme === p.id)];
  return [carte("Incidents et déploiements (30 jours)", liste.length ? el("div", { class: "pile" }, liste.map(carteAlerte)) : vide("ok", "Aucun incident", "Les pannes et déploiements apparaîtront ici."), "large")];
}

export function monter(z, pid, onglet = "performances") {
  const trouver = () => etat.donnees.plateformes.find(p => p.id === pid);
  if (!trouver()) { z.replaceChildren(vide("inconnu", "Ce site n'existe plus", "Choisissez-en un autre dans le menu.")); return () => {}; }
  if (!ONGLETS[onglet]) onglet = "performances";
  const tete = el("div", { class: "entete" }), chiffres = el("div", { class: "indicateurs" }), alertes = el("div", { class: "pile" }), corps = el("div", {}), jours = el("div", {});
  z.replaceChildren(tete, chiffres, alertes,
    el("nav", { class: "onglets", "aria-label": "Rubriques du site" }, Object.entries(ONGLETS).map(([cle, nom]) => el("a", { href: `#/site/${pid}/${cle}`, "aria-current": cle === onglet ? "page" : null }, nom))), corps);

  async function charger() {
    const d = await api(`/api/plateformes/${pid}?heures=${onglet === "performances" ? heuresAffichees() : 720}`), p = trouver();
    if (!p || !corps.isConnected) return;
    if (onglet === "trafic") corps.replaceChildren(el("div", { class: "grille" }, trafic(p, d)));
    else if (onglet === "securite") corps.replaceChildren(el("div", { class: "grille" }, securite(p, d)));
    else if (onglet === "performances") jours.replaceChildren(carte("Disponibilité sur 30 jours", el("div", { class: "pile" }, Object.entries(d.jours).map(([g, t]) => {
      const nom = { site: "Site", api: "API" }[g];
      return el("div", { class: "rangee-dispo" }, el("strong", {}, nom), barreDispo(t, `${nom}, 30 jours`, true), el("span", {}, pct(cible(p, g)?.j30.pct)));
    }))));
  }

  if (onglet === "performances") {
    const graphes = el("div", { class: "grille courbes" });
    corps.append(jours, barreCourbes(() => {}), graphes);
    if (!trouver().railway) corps.append(carte(null, brancherTrafic(trouver())));
    ouvrirCourbes(graphes, pid);
  }

  return function maj(premiere) {
    const p = trouver();
    if (!p) { location.hash = "#/"; return; }
    const [ton, texte] = situation(p), s = cible(p, "site"), a = cible(p, "api");
    tete.replaceChildren(el("div", { class: "identite" }, monogramme(p), el("div", {}, el("h1", {}, p.nom, badge(ton, texte)), lienExterne(p.url))),
      el("div", { class: "groupe" }, el("button", { onclick: () => ouvrirFiche(trouver()) }, icone("crayon"), "Modifier")));
    chiffres.replaceChildren(
      indicateur("Site", ms(s.dernier?.ok ? s.dernier.ms : null), s.dernier?.ok === 0 ? s.dernier.detail : "temps de réponse", s.dernier?.ok === 0 ? "critique" : ""),
      indicateur("API", a ? ms(a.dernier?.ok ? a.dernier.ms : null) : "—", !a ? "non configurée" : a.dernier?.ok === 0 ? a.dernier.detail : "temps de réponse", a?.dernier?.ok === 0 ? "critique" : ""),
      indicateur("Disponibilité 24 h", pct(s.h24.pct), "du site"),
      indicateur("Utilisateurs", nombre(p.stats?.utilisateurs.total), p.stats ? "comptes" : "à brancher", "", `#/site/${pid}/trafic`),
      indicateur("Visiteurs", nombre(p.visiteurs), p.railway ? "aujourd'hui" : "à brancher", "", `#/site/${pid}/trafic`),
      indicateur("Sécurité", p.securite.note === null ? "—" : `${p.securite.note}/100`, "note de l'audit", tonNote(p.securite.note), `#/site/${pid}/securite`));
    alertes.replaceChildren(...(onglet === "incidents" ? [] : reelles(pid).map(carteAlerte)));
    if (onglet === "incidents") corps.replaceChildren(el("div", { class: "grille" }, incidents(p)));
    else charger().catch(() => {});   // le menu signale déjà une perte de connexion
    if (!premiere && onglet === "performances") rafraichirDirect();
  };
}
