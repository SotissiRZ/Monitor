import { brancherUtilisateurs, carte, colonnes, entete, indicateur, monogramme, vide } from "../composants.js";
import { el, pluriel } from "../dom.js";
import { etat } from "../etat.js";

const nombre = v => v === null || v === undefined ? "—" : Math.round(v).toLocaleString("fr-FR");
const somme = (liste, lire) => liste.length ? liste.reduce((a, p) => a + (lire(p) || 0), 0) : null;

export function monter(z) {
  const chiffres = el("div", { class: "indicateurs" }), corps = el("div", {});
  z.replaceChildren(entete("Visiteurs", "Qui vient sur vos sites."), chiffres, corps);
  return function maj() {
    const ps = etat.donnees.plateformes, comptes = ps.filter(p => p.stats), visites = ps.filter(p => p.visites);
    const portee = (l, texte) => l.length === ps.length ? texte : l.length ? `${texte}, sur ${pluriel(l.length, "site")}` : "à brancher";
    const connectes = comptes.filter(p => p.stats.utilisateurs.connectes);
    const suivi = etat.donnees.compte.admin || comptes.length > 0;  // sans connecteur, ces chiffres resteraient vides
    chiffres.replaceChildren(...[
      suivi && indicateur("Comptes", nombre(somme(comptes, p => p.stats.utilisateurs.total)), portee(comptes, "au total")),
      suivi && indicateur("Inscriptions", nombre(somme(comptes, p => p.stats.utilisateurs.inscrits?.h24)), portee(comptes, "en 24 h")),
      suivi && indicateur("Connectés", nombre(somme(connectes, p => p.stats.utilisateurs.connectes.h24)), comptes.length && !connectes.length ? "non enregistrés par les sites" : portee(connectes, "en 24 h")),
      indicateur("Visiteurs", nombre(somme(visites, p => p.visiteurs)), portee(visites, "aujourd'hui")),
      indicateur("Pages vues", nombre(somme(visites, p => p.vues)), portee(visites, "aujourd'hui"))].filter(Boolean));
    if (!ps.length) { corps.replaceChildren(carte(null, vide("inconnu", "Aucun site surveillé"))); return; }
    const sansCompte = ps.filter(p => !p.reglages.stats), sansTrafic = ps.filter(p => !p.visites);
    const cumul = new Map();
    for (const p of comptes) for (const j of p.stats.utilisateurs.par_jour) cumul.set(j.jour, (cumul.get(j.jour) || 0) + j.n);
    const cellule = v => el("td", { class: v === null || v === undefined ? "n rien" : "n" }, nombre(v));
    corps.replaceChildren(
      carte("Par site", el("div", { class: "defile" }, el("table", { class: "matrice" },
        el("thead", {}, el("tr", {}, ["Site", ...(suivi ? ["Comptes", "Inscrits 24 h", "Inscrits 30 j", "Connectés 24 h"] : []), "Visiteurs du jour", "Pages vues du jour"].map((t, i) => el("th", { scope: "col", class: i ? "n" : null }, t)))),
        el("tbody", {}, ps.map(p => { const u = p.stats?.utilisateurs; return el("tr", {}, el("th", { scope: "row" }, el("a", { class: "identite", href: `#/site/${p.id}/trafic` }, monogramme(p), el("strong", {}, p.nom))),
          suivi && cellule(u?.total), suivi && cellule(u?.inscrits?.h24), suivi && cellule(u?.inscrits?.j30), suivi && cellule(u?.connectes?.h24), cellule(p.visiteurs), cellule(p.vues)); }))))),
      ...(comptes.length ? [carte("Inscriptions par jour, tous sites", colonnes([...cumul].map(([jour, n]) => ({ jour, n })), 30, "inscriptions"))] : []),
      el("div", { class: "grille" }, etat.donnees.compte.admin && sansCompte.length > 0 && carte(null, brancherUtilisateurs(...sansCompte)), sansTrafic.length > 0 && carte("Comptez vos visiteurs", [el("p", { class: "doux" }, "Une ligne à coller sur chaque site, quel que soit son hébergeur. Choisissez un site pour obtenir la sienne :"),
          el("div", { class: "groupe choix-sites" }, sansTrafic.map(p => el("button", { onclick: () => { location.hash = `#/site/${p.id}/trafic`; } }, p.nom)))])));
  };
}
