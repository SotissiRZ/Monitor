import { brancherTrafic, brancherUtilisateurs, carte, colonnes, entete, indicateur, monogramme, vide } from "../composants.js";
import { el } from "../dom.js";
import { etat } from "../etat.js";

const nombre = v => v === null || v === undefined ? "—" : Math.round(v).toLocaleString("fr-FR");
const somme = (liste, lire) => liste.length ? liste.reduce((a, p) => a + (lire(p) || 0), 0) : null;

export function monter(z) {
  const chiffres = el("div", { class: "indicateurs" }), corps = el("div", {});
  z.replaceChildren(entete("Utilisateurs et trafic", "Qui utilise vos sites : comptes, inscriptions, connexions et visites."), chiffres, corps);
  return function maj() {
    const ps = etat.donnees.plateformes, comptes = ps.filter(p => p.stats), visites = ps.filter(p => p.railway);
    const portee = (l, texte) => l.length === ps.length ? texte : l.length ? `${texte}, ${l.length} site(s) sur ${ps.length}` : "à brancher";
    const connectes = comptes.filter(p => p.stats.utilisateurs.connectes);
    chiffres.replaceChildren(
      indicateur("Comptes", nombre(somme(comptes, p => p.stats.utilisateurs.total)), portee(comptes, "au total")),
      indicateur("Inscriptions", nombre(somme(comptes, p => p.stats.utilisateurs.inscrits?.h24)), portee(comptes, "en 24 h")),
      indicateur("Connectés", nombre(somme(connectes, p => p.stats.utilisateurs.connectes.h24)), comptes.length && !connectes.length ? "non enregistrés par les sites" : portee(connectes, "en 24 h")),
      indicateur("Visiteurs", nombre(somme(visites, p => p.visiteurs)), portee(visites, "aujourd'hui")),
      indicateur("Requêtes", nombre(somme(visites, p => p.requetes)), portee(visites, "en 24 h")));
    if (!ps.length) { corps.replaceChildren(carte(null, vide("inconnu", "Aucun site surveillé"))); return; }
    const sansCompte = ps.filter(p => !p.reglages.stats), sansTrafic = ps.filter(p => !p.railway), noms = l => l.map(p => p.nom).join(", ");
    const cumul = new Map();
    for (const p of comptes) for (const j of p.stats.utilisateurs.par_jour) cumul.set(j.jour, (cumul.get(j.jour) || 0) + j.n);
    const cellule = v => el("td", { class: "n" }, nombre(v));
    corps.replaceChildren(
      carte("Par site", el("div", { class: "defile" }, el("table", { class: "matrice" },
        el("thead", {}, el("tr", {}, ["Site", "Comptes", "Inscrits 24 h", "Inscrits 30 j", "Connectés 24 h", "Visiteurs du jour", "Requêtes 24 h"].map((t, i) => el("th", { scope: "col", class: i ? "n" : null }, t)))),
        el("tbody", {}, ps.map(p => { const u = p.stats?.utilisateurs; return el("tr", {}, el("th", { scope: "row" }, el("a", { class: "identite", href: `#/site/${p.id}/trafic` }, monogramme(p), p.nom)),
          cellule(u?.total), cellule(u?.inscrits?.h24), cellule(u?.inscrits?.j30), cellule(u?.connectes?.h24), cellule(p.visiteurs), cellule(p.requetes)); }))))),
      ...(comptes.length ? [carte("Inscriptions par jour, tous sites", colonnes([...cumul].map(([jour, n]) => ({ jour, n })), 30, "inscriptions"))] : []),
      el("div", { class: "grille" }, sansCompte.length > 0 && carte(`Utilisateurs : ${noms(sansCompte)}`, brancherUtilisateurs(...sansCompte)), sansTrafic.length > 0 && carte(`Trafic : ${noms(sansTrafic)}`, brancherTrafic(...sansTrafic))));
  };
}
