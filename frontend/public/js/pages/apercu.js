import { barreDispo, badge, carte, carteAlerte, entete, indicateur, monogramme, vide } from "../composants.js";
import { barreCourbes, ouvrirCourbes, rafraichirDirect } from "../courbes.js";
import { $, duree, el, ms, pastille, pct } from "../dom.js";
import { cible, etat, reelles, situation, verdict } from "../etat.js";
import { ouvrirFiche } from "../fiche.js";
import { tendance } from "../graphique.js";
import { icone } from "../icones.js";

const moyenne = v => v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;

function indicateurs() {
  const { plateformes: ps, maintenant, journal } = etat.donnees, pb = reelles();
  const sites = ps.map(p => cible(p, "site")), enLigne = ps.filter(p => p.cibles.every(c => c.dernier?.ok)).length;
  const temps = sites.filter(c => c.dernier?.ok).map(c => c.dernier.ms), lent = ps.filter(p => cible(p, "site").dernier?.ok).sort((a, b) => cible(b, "site").dernier.ms - cible(a, "site").dernier.ms)[0];
  const echeances = ps.flatMap(p => [[p.certificat, "certificat du cadenas", p], [p.domaine, "nom de domaine", p]]).filter(e => e[0] !== null).sort((a, b) => a[0] - b[0]);
  const dernier = journal.find(a => a.gravite !== "info"), [proche] = echeances;
  return [
    indicateur("Sites en ligne", `${enLigne} / ${ps.length}`, enLigne === ps.length ? "tous répondent" : `${ps.length - enLigne} en panne ou en attente`, enLigne === ps.length ? "ok" : "critique"),
    indicateur("En ligne sur 24 h", pct(moyenne(sites.map(c => c.h24.pct).filter(v => v !== null))), "du temps, en moyenne"),
    indicateur("Vitesse de réponse", ms(moyenne(temps)), lent ? `le plus lent : ${lent.nom}` : "en attente"),
    indicateur("Problèmes ouverts", String(pb.length), pb.length ? "à traiter maintenant" : dernier ? `dernier il y a ${duree(maintenant - dernier.fin)}` : "aucun incident relevé", pb.length ? pb[0].gravite : "ok", "#/incidents"),
    indicateur("Prochain renouvellement", proche ? `${proche[0]} j` : "—", proche ? `${proche[1]}, ${proche[2].nom}` : "en attente", proche && proche[0] <= 14 ? "haute" : ""),
  ];
}

function ligneSite(p) {
  const s = cible(p, "site"), a = cible(p, "api"), [ton, texte] = situation(p);
  return el("a", { class: "site", href: `#/site/${p.id}` },
    el("span", { class: "identite" }, monogramme(p), el("span", {}, el("strong", {}, p.nom), el("span", { class: "doux" }, p.url.replace(/^https:\/\/|\/$/g, "")))),
    badge(ton, texte),
    el("span", { class: "mesure" }, el("b", {}, ms(s.dernier?.ok ? s.dernier.ms : null)), el("span", { class: "doux" }, a ? `serveur ${a.dernier?.ok ? ms(a.dernier.ms) : a.dernier ? "en panne" : "…"}` : "")),
    el("span", { class: "zone-tendance" }, tendance(p.courbe, `Temps de réponse de ${p.nom} sur 24 h`)),
    el("span", { class: "zone-dispo" }, barreDispo(s.barre, `Disponibilité de ${p.nom} sur 24 h`), el("b", {}, pct(s.h24.pct))),
    icone("fleche"));
}

export function monter(z) {
  const etatGeneral = el("section", { id: "verdict", role: "status" }), chiffres = el("div", { class: "indicateurs" }), alertes = el("div", {}), sites = el("div", { class: "sites" });
  const graphe = el("div", { class: "grille courbes" });
  z.replaceChildren(entete("Vue d'ensemble", "Vos sites, en direct.", el("button", { class: "principal", onclick: () => ouvrirFiche(null) }, icone("plus"), "Ajouter un site")),
    etatGeneral, chiffres, alertes, carte("Mes sites", [el("div", { class: "site site-tete", "aria-hidden": "true" }, ["Site", "État", "Vitesse", "Vitesse sur 24 h", "En ligne sur 24 h"].map(t => el("span", {}, t))), sites], "liste"),
    ...(etat.donnees.plateformes.length > 1 ? [el("div", { class: "section" }, el("h2", {}, "Comparer la vitesse des sites"), barreCourbes(() => {})), graphe] : []));
  if (etat.donnees.plateformes.length > 1) ouvrirCourbes(graphe, null);

  return function maj(premiere) {
    const [ton, titre, sous] = verdict(), pb = reelles(), ps = etat.donnees.plateformes;
    etatGeneral.className = ton;
    etatGeneral.replaceChildren(pastille(ton), el("div", {}, el("strong", {}, titre), el("p", { class: "doux" }, sous)));
    chiffres.replaceChildren(...indicateurs());
    alertes.replaceChildren(...(pb.length ? [carte("À traiter", el("div", { class: "pile" }, pb.slice(0, 5).map(carteAlerte)), "", el("a", { href: "#/incidents" }, "Tous les incidents"))] : []));
    // Du plus préoccupant au plus sain : ce qui demande de l'attention reste en haut.
    const rang = p => ["critique", "haute", "moyenne", "inconnu", "ok"].indexOf(situation(p)[0]);
    sites.replaceChildren(...(ps.length ? [...ps].sort((a, b) => rang(a) - rang(b)).map(ligneSite) : [vide("inconnu", "Aucun site pour l'instant", "Un nom et une adresse suffisent pour commencer.")]));
    if (!premiere && ps.length > 1) rafraichirDirect();
  };
}
