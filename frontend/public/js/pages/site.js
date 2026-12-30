import { api } from "../api.js";
import { badge, barreDispo, carte, carteAlerte, indicateur, lienExterne, monogramme, vide } from "../composants.js";
import { barreCourbes, heuresAffichees, ouvrirCourbes, rafraichirDirect } from "../courbes.js";
import { el, ms, pct, tableau } from "../dom.js";
import { cible, conseils, etat, reelles, situation } from "../etat.js";
import { ouvrirFiche } from "../fiche.js";
import { icone } from "../icones.js";
import { controles } from "./securite.js";

const ONGLETS = { performances: "Performances", trafic: "Trafic et visiteurs", securite: "Sécurité", incidents: "Incidents" };
const aBrancher = p => el("div", { class: "vide" }, icone("pouls"), el("strong", {}, "Données Railway non branchées"),
  el("span", { class: "doux" }, "Le jeton de projet Railway donne les visiteurs, les ressources, les erreurs et les attaques."),
  el("button", { class: "principal", onclick: () => ouvrirFiche(p) }, "Ajouter le jeton"));

// Barres horizontales : comparer des quantités, valeur écrite à côté.
const barres = lignes => {
  const max = Math.max(1, ...lignes.map(l => l[1]));
  return el("ul", { class: "barres" }, lignes.map(([nom, n, ton]) => el("li", {}, el("span", {}, nom), el("b", {}, n.toLocaleString("fr-FR")),
    el("i", { class: ton || "", style: { width: `${100 * n / max}%` } }))));
};

function trafic(p, d) {
  const total = Object.values(d.codes).reduce((a, b) => a + b, 0), n = c => d.codes[c] || 0;
  if (!p.railway) return [carte(null, aBrancher(p), "large")];
  return [
    carte("Visiteurs par jour (estimation)", d.visiteurs.length ? barres(d.visiteurs.slice(-14).reverse().map(v => [v.jour.split("-").reverse().slice(0, 2).join("/"), v.n])) : vide("inconnu", "Aucun visiteur relevé")),
    carte("Pages les plus vues", d.pages.length ? barres(d.pages.map(v => [v.chemin, v.n])) : vide("inconnu", "Aucune page relevée")),
    carte("Réponses du serveur", total ? [barres([["Réussies (2xx)", n("2xx")], ["Redirections (3xx)", n("3xx")], ["Refusées ou introuvables (4xx)", n("4xx")], ["Erreurs serveur (5xx)", n("5xx"), "critique"]]),
      el("p", { class: "doux" }, `95 % des requêtes récentes en moins de ${ms(d.p95)}.${d.services.tronque ? " Trafic élevé : chiffres partiels." : ""}`)] : vide("inconnu", "Aucune requête relevée"), "large")];
}

function securite(p, d) {
  return [
    carte("Contrôles", el("ul", { class: "controles" }, controles(p).map(c => el("li", {}, badge(c.ton, c.court), el("div", {}, el("strong", {}, c.nom), el("span", { class: "doux" }, c.texte)))))),
    carte("Activité suspecte (15 dernières minutes)", !p.railway ? aBrancher(p) : d.suspects.length
      ? tableau(["Adresse", "Type", "Exemple", "Nombre"], d.suspects.map(v => [v.ip, v.genre === "scan" ? "Recherche de failles" : "Échec de connexion", v.exemple, v.n]))
      : vide("ok", "Rien de suspect", "Ni attaque sur les connexions, ni recherche de failles.")),
    ...(conseils(p.id).length ? [carte("Conseils", el("div", { class: "pile" }, conseils(p.id).map(carteAlerte)), "large")] : [])];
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
    if (!trouver().railway) corps.append(carte(null, aBrancher(trouver())));
    ouvrirCourbes(graphes, pid);
  }

  return function maj(premiere) {
    const p = trouver();
    if (!p) { location.hash = "#/"; return; }
    const [ton, texte] = situation(p), s = cible(p, "site"), a = cible(p, "api"), depuis = s.j30.depuis && etat.donnees.maintenant - s.j30.depuis < 29 * 86400;
    tete.replaceChildren(el("div", { class: "identite" }, monogramme(p), el("div", {}, el("h1", {}, p.nom, badge(ton, texte)), lienExterne(p.url))),
      el("div", { class: "groupe" }, el("button", { onclick: () => ouvrirFiche(trouver()) }, icone("crayon"), "Modifier")));
    chiffres.replaceChildren(
      indicateur("Site", ms(s.dernier?.ok ? s.dernier.ms : null), s.dernier?.ok === 0 ? s.dernier.detail : "temps de réponse", s.dernier?.ok === 0 ? "critique" : ""),
      indicateur("API", a ? ms(a.dernier?.ok ? a.dernier.ms : null) : "—", !a ? "non configurée" : a.dernier?.ok === 0 ? a.dernier.detail : "temps de réponse", a?.dernier?.ok === 0 ? "critique" : ""),
      indicateur("Disponibilité 24 h", pct(s.h24.pct), "du site"),
      indicateur("Disponibilité 30 j", pct(s.j30.pct), depuis ? "depuis l'ajout du site" : "du site"),
      indicateur("Visiteurs", p.visiteurs === null ? "—" : p.visiteurs.toLocaleString("fr-FR"), p.railway ? "aujourd'hui" : "Railway à brancher"));
    alertes.replaceChildren(...(onglet === "incidents" ? [] : reelles(pid).map(carteAlerte)));
    if (onglet === "incidents") corps.replaceChildren(el("div", { class: "grille" }, incidents(p)));
    else charger().catch(() => {});   // le menu signale déjà une perte de connexion
    if (!premiere && onglet === "performances") rafraichirDirect();
  };
}
