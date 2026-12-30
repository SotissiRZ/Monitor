import { badge, carte, entete, indicateur, monogramme, vide } from "../composants.js";
import { el } from "../dom.js";
import { etat, ORDRE } from "../etat.js";

export const tonNote = n => n === null ? "inconnu" : n >= 90 ? "ok" : n >= 70 ? "moyenne" : "critique";
const aCorriger = p => p.securite.controles.filter(c => ORDRE.includes(c.ton)).sort((a, b) => ORDRE.indexOf(a.ton) - ORDRE.indexOf(b.ton));
const ligne = (c, tete, titre) => el("li", {}, badge(c.ton, tete), el("div", {}, el("strong", {}, titre), el("span", { class: "doux" }, c.texte), c.corriger && el("span", {}, el("b", {}, "À faire "), c.corriger)));

const jauge = n => el("div", { class: `note ${tonNote(n)}` }, el("b", {}, n === null ? "—" : String(n)), el("span", { class: "doux" }, n === null ? "en attente" : "sur 100"),
  el("div", { class: "jauge" }, el("i", { style: { width: `${n ?? 0}%` } })));

// Tous les contrôles d'un site : d'abord ce qui est à corriger, puis le reste.
export function ficheSecurite(p) {
  const { controles, note } = p.securite, pb = aCorriger(p), bons = controles.filter(c => !pb.includes(c));
  if (!controles.length) return vide("inconnu", "Audit en cours", "Résultats dans moins d'une minute.");
  return [jauge(note), pb.length > 0 && el("ul", { class: "controles" }, pb.map(c => ligne(c, c.court, c.nom))),
    el("details", { class: "bons", open: pb.length ? null : "" }, el("summary", {}, `${bons.filter(c => c.ton === "ok").length} contrôles réussis`), el("ul", { class: "controles" }, bons.map(c => ligne(c, c.court, c.nom))))];
}

export function monter(z) {
  const chiffres = el("div", { class: "indicateurs" }), corps = el("div", {});
  z.replaceChildren(entete("Sécurité", "Audit de chaque site toutes les heures, vu de l'extérieur, avec la correction à faire."), chiffres, corps);
  return function maj() {
    const ps = etat.donnees.plateformes, tous = ps.flatMap(p => p.securite.controles), n = (...tons) => tous.filter(c => tons.includes(c.ton)).length;
    const notes = ps.map(p => p.securite.note).filter(v => v !== null), moyenne = notes.length ? Math.round(notes.reduce((a, b) => a + b, 0) / notes.length) : null;
    const suivis = ps.filter(p => p.attaques !== null), attaques = suivis.reduce((a, p) => a + p.attaques, 0);
    chiffres.replaceChildren(
      indicateur("Note moyenne", moyenne === null ? "—" : `${moyenne}/100`, `${n("ok")} contrôles réussis sur ${tous.length}`, tonNote(moyenne)),
      indicateur("Dangers", String(n("critique", "haute")), n("critique", "haute") ? "à corriger tout de suite" : "aucun danger détecté", n("critique", "haute") ? "critique" : "ok"),
      indicateur("À améliorer", String(n("moyenne")), "protection incomplète", n("moyenne") ? "moyenne" : "ok"),
      indicateur("Tentatives suspectes", suivis.length ? String(attaques) : "—", !suivis.length ? "trafic non disponible" : suivis.length < ps.length ? `en 15 min, sur ${suivis.length} site(s) lu(s)` : "en 15 min", !suivis.length ? "inconnu" : attaques ? "moyenne" : "ok"));
    if (!tous.length) { corps.replaceChildren(carte(null, vide("inconnu", ps.length ? "Audit en cours" : "Aucun site à contrôler"))); return; }
    const reste = ps.flatMap(p => aCorriger(p).map(c => [p, c])).sort((a, b) => ORDRE.indexOf(a[1].ton) - ORDRE.indexOf(b[1].ton));
    // Même correction sur plusieurs sites : une seule ligne.
    const groupes = new Map();
    for (const [p, c] of reste) { const g = groupes.get(c.id) || groupes.set(c.id, { c, sites: [] }).get(c.id); g.sites.push([p, c]); }
    const modele = ps.reduce((a, p) => p.securite.controles.length > a.length ? p.securite.controles : a, []);
    corps.replaceChildren(
      el("div", { class: "grille notes" }, ps.map(p => el("a", { class: "carte", href: `#/site/${p.id}/securite` }, el("span", { class: "identite" }, monogramme(p), el("strong", {}, p.nom)), jauge(p.securite.note),
        el("span", { class: "doux" }, aCorriger(p).length ? `${aCorriger(p).length} point(s) à corriger` : "Rien à corriger")))),
      ...(groupes.size ? [carte("À corriger, par ordre d'importance", el("ul", { class: "controles" }, [...groupes.values()].map(({ c, sites }) => el("li", {}, badge(c.ton, { critique: "Critique", haute: "Haute", moyenne: "Moyenne" }[c.ton]),
        el("div", {}, el("strong", {}, c.nom), sites.map(([p, x]) => el("span", { class: "doux" }, `${p.nom} : ${x.texte}`)), el("span", {}, el("b", {}, "À faire "), c.corriger))))))] : []),
      carte("Tous les contrôles", el("div", { class: "defile" }, el("table", { class: "matrice" },
        el("thead", {}, el("tr", {}, ["Contrôle", ...ps.map(p => p.nom)].map(t => el("th", { scope: "col" }, t)))),
        el("tbody", {}, modele.map(m => el("tr", {}, el("th", { scope: "row" }, m.nom), ps.map(p => {
          const c = p.securite.controles.find(x => x.id === m.id);
          return el("td", { title: c?.texte ?? null }, c ? badge(c.ton, c.court) : "—");
        }))))))));
  };
}
