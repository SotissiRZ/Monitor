import { envoyer } from "../api.js";
import { copier, anneau, annoncer, badge, carte, couleurSite, entete, indicateur, monogramme, puceSite, resoudre, segments, vide } from "../composants.js";
import { el, pastille, pluriel } from "../dom.js";
import { etat, GRAVITES, ORDRE } from "../etat.js";
import { icone } from "../icones.js";

export const tonNote = n => n === null ? "inconnu" : n >= 90 ? "ok" : n >= 70 ? "moyenne" : "critique";
const aCorriger = p => p.securite.controles.filter(c => ORDRE.includes(c.ton)).sort((a, b) => ORDRE.indexOf(a.ton) - ORDRE.indexOf(b.ton));
const brut = c => c.texte.replace(" (dernier résultat connu)", "");
const ligne = (c, tete, titre, pid) => el("li", {}, badge(c.ton, tete), el("div", {}, el("strong", {}, titre), el("span", { class: "doux" }, c.texte), c.corriger && el("p", { class: "correction" }, el("b", {}, "À faire "), c.corriger), c.technique && el("p", { class: "technique" }, `Pour votre développeur : ${c.technique}`)), pid && resoudre(pid, `securite:${c.id}:${pid}`));

const appreciation = n => n === null ? "En attente" : n >= 90 ? "Très bonne" : n >= 70 ? "Correcte" : "Insuffisante";

// Tous les contrôles d'un site : d'abord ce qui est à corriger, puis le reste.
export function ficheSecurite(p) {
  const { controles, note } = p.securite, pb = aCorriger(p), bons = controles.filter(c => !pb.includes(c));
  if (!controles.length) return vide("inconnu", "Vérification en cours", "Résultats dans moins d'une minute.");
  return [el("div", { class: "note" }, anneau(note, tonNote(note)), el("div", {}, el("strong", {}, `Protection : ${appreciation(note).toLowerCase()}`), el("span", { class: "doux" }, pb.length ? `${pluriel(pb.length, "point")} à corriger sur ${controles.length} vérifiés` : `Les ${controles.length} points vérifiés sont bons`))), pb.length > 0 && el("ul", { class: "controles" }, pb.map(c => ligne(c, c.court, c.nom, p.id))),
    el("details", { class: "bons", open: pb.length ? null : "" }, el("summary", {}, `Voir ${pluriel(bons.length, "autre point vérifié", "autres points vérifiés")}`), el("ul", { class: "controles" }, bons.map(c => ligne(c, c.court, c.nom))))];
}

// Chercher des failles sur un site n'est permis qu'à son responsable : il le prouve en publiant un code.
export function preuve(p) {
  const code = p.code_preuve;
  const verifier = el("button", { class: "principal", onclick: async () => {
    verifier.disabled = true; verifier.textContent = "Recherche du code…";
    try { await envoyer("POST", `/api/plateformes/${p.id}/preuve`); annoncer("C'est confirmé. La vérification complète démarre."); etat.recharger(); }
    catch (e) { annoncer(e.message, "critique"); }
    verifier.disabled = false; verifier.textContent = "J'ai placé le code, vérifier";
  } }, "J'ai placé le code, vérifier");
  const choix = (titre, texte, valeur) => el("li", {}, el("strong", {}, titre), el("span", { class: "doux" }, texte), el("div", { class: "a-copier" }, el("code", {}, valeur), copier(valeur)));
  return el("div", { class: "guide" }, el("span", { class: "guide-ico" }, icone("cle")), el("div", {}, el("h3", {}, "Débloquez la vérification complète"),
    el("p", { class: "doux" }, "Nous cherchons aussi les fichiers privés exposés et les clés oubliées. Pour que personne ne le fasse à votre place, montrez que ce site est à vous. Choisissez une seule façon :"),
    el("ul", { class: "choix" },
      choix("Dans la page d'accueil", "Collez cette ligne dans l'en-tête de la page (partie « head »). La plupart des outils de création de site ont une case pour cela.", `<meta name="monitor-verification" content="${code}">`),
      choix("Avec un fichier", "Créez à la racine du site un fichier monitor.txt qui contient seulement :", code),
      choix("Dans le nom de domaine", "Ajoutez un enregistrement de type TXT :", `monitor-verification=${code}`)),
    el("div", {}, verifier)));
}

const FAMILLES = [
  ["Informations privées", "cle", ["fichiers", "cles", "debug", "sources", "versions", "diagnostic"]],
  ["Accès et comptes", "securite", ["admin", "docs", "cors", "cookies"]],
  ["Visite de votre site", "cadenas", ["https", "chiffrement", "certificat", "entetes"]],
  ["Nom de domaine et e-mails", "globe", ["domaine", "courriel", "parefeu"]],
  ["Logiciels", "reglages", ["django"]],
];
let seulement = false;  // garde le filtre quand la page se rafraîchit

// Un contrôle réussi reste discret ; seul ce qui demande une action est coloré.
function matrice(ps, modele) {
  const connus = FAMILLES.flatMap(f => f[2]), autres = modele.filter(m => !connus.includes(m.id)).map(m => m.id);
  const lire = (p, id) => p.securite.controles.find(c => c.id === id), pb = c => c && ORDRE.includes(c.ton);
  const serre = ps.length > 4;  // beaucoup de sites : une icône par case, le texte au survol
  const case_ = (p, id) => {
    const c = lire(p, id);
    return el("td", { class: pb(c) ? `pb ${c.ton}` : null }, !c ? el("span", { class: "doux" }, "—")
      : el("a", { href: `#/site/${p.id}/securite`, title: serre ? `${p.nom} : ${c.court}. ${c.texte}` : c.texte, "aria-label": serre ? `${p.nom}, ${c.nom} : ${c.court}` : null, class: `case ${c.ton}` }, pastille(c.ton), !serre && c.court));
  };
  const corps = () => [...FAMILLES, ["Autres", "reglages", autres]].flatMap(([nom, ico, ids]) => {
    const presents = ids.map(id => modele.find(m => m.id === id)).filter(Boolean), n = presents.reduce((a, m) => a + ps.filter(p => pb(lire(p, m.id))).length, 0);
    const vus = presents.filter(m => !seulement || ps.some(p => pb(lire(p, m.id))));
    return vus.length ? [el("tbody", {}, el("tr", { class: "famille" }, el("th", { scope: "rowgroup", colspan: ps.length + 1 },
      el("span", {}, icone(ico), nom, el("small", {}, n ? `${n} à corriger` : "Tout est bon")))),
      vus.map(m => el("tr", {}, el("th", { scope: "row" }, m.nom), ps.map(p => case_(p, m.id)))))] : [];
  });
  const tete = el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "Point vérifié"), ps.map(p => el("th", { scope: "col" }, el("a", { class: "identite", title: p.nom, href: `#/site/${p.id}/securite` },
    monogramme(p), el("span", {}, el("strong", {}, p.nom), el("span", { class: "doux" }, p.securite.note === null ? "en attente" : `${p.securite.note}/100`)))))));
  const table = el("table", { class: serre ? "matrice serree" : "matrice", style: serre ? { minWidth: `${190 + 78 * ps.length}px` } : {} });
  const boutons = [["Tous", false], ["À corriger", true]].map(([t, v]) => el("button", { onclick: () => { seulement = v; dessiner(); } }, t));
  function dessiner() {
    boutons.forEach((b, i) => b.setAttribute("aria-pressed", String(seulement === (i === 1))));
    const lignes = corps();
    table.replaceChildren(tete, ...(lignes.length ? lignes : [el("tbody", {}, el("tr", {}, el("td", { colspan: ps.length + 1 }, vide("ok", "Rien à corriger"))))]));
  }
  dessiner();
  return carte("Tous les points vérifiés", [el("div", { class: "defile" }, table), serre && el("p", { class: "legende-cases doux" }, [["ok", "Bon"], ["moyenne", "À améliorer"], ["critique", "Danger"], ["inconnu", "Pas encore connu"]].map(([t, nom]) => el("span", {}, pastille(t), nom)), el("span", {}, "Touchez une icône pour voir le détail."))], "", segments("Points affichés", ...boutons));
}

export function monter(z) {
  const chiffres = el("div", { class: "indicateurs" }), corps = el("div", {});
  z.replaceChildren(entete("Sécurité", "Vos sites sont-ils bien protégés ? Vérifié plusieurs fois par jour."), chiffres, corps);
  return function maj() {
    const ps = etat.donnees.plateformes, tous = ps.flatMap(p => p.securite.controles), n = (...tons) => tous.filter(c => tons.includes(c.ton)).length;
    const notes = ps.map(p => p.securite.note).filter(v => v !== null), moyenne = notes.length ? Math.round(notes.reduce((a, b) => a + b, 0) / notes.length) : null;
    const suivis = ps.filter(p => p.attaques !== null), attaques = suivis.reduce((a, p) => a + p.attaques, 0);
    chiffres.replaceChildren(
      indicateur("Note moyenne", moyenne === null ? "—" : `${moyenne}/100`, `${n("ok")} points réussis sur ${tous.length}`, tonNote(moyenne)),
      indicateur("Dangers", String(n("critique", "haute")), n("critique", "haute") ? "à corriger tout de suite" : "aucun danger détecté", n("critique", "haute") ? "critique" : "ok"),
      indicateur("À améliorer", String(n("moyenne")), "protection incomplète", n("moyenne") ? "moyenne" : "ok"),
      ...(!suivis.length ? [] : [indicateur("Tentatives suspectes", suivis.length ? String(attaques) : "—", !suivis.length ? "trafic non disponible" : suivis.length < ps.length ? `en 15 min, sur ${pluriel(suivis.length, "site")}` : "en 15 min", !suivis.length ? "inconnu" : attaques ? "moyenne" : "ok")]));
    if (!tous.length) { corps.replaceChildren(carte(null, vide("inconnu", ps.length ? "Vérification en cours" : "Aucun site à vérifier"))); return; }
    const reste = ps.flatMap(p => aCorriger(p).map(c => [p, c])).sort((a, b) => ORDRE.indexOf(a[1].ton) - ORDRE.indexOf(b[1].ton));
    // Même correction sur plusieurs sites : une seule ligne.
    const groupes = new Map();
    for (const [p, c] of reste) { const g = groupes.get(c.id) || groupes.set(c.id, { c, sites: [] }).get(c.id); g.sites.push([p, c]); }
    const modele = ps.reduce((a, p) => p.securite.controles.length > a.length ? p.securite.controles : a, []);
    corps.replaceChildren(
      el("div", { class: "grille notes" }, ps.map(p => el("a", { class: "carte", href: `#/site/${p.id}/securite` }, anneau(p.securite.note, tonNote(p.securite.note)),
        el("div", {}, el("strong", {}, p.nom), el("span", {}, appreciation(p.securite.note)), el("span", { class: "doux" }, p.securite.note === null ? "Première vérification en cours" : aCorriger(p).length ? `${pluriel(aCorriger(p).length, "point")} à corriger` : "Rien à corriger"))))),
      ...(groupes.size ? [carte("À corriger, par ordre d'importance", el("ul", { class: "controles" }, [...groupes.values()].map(({ c, sites }) => el("li", {}, badge(c.ton, GRAVITES[c.ton]),
        el("div", {}, el("strong", {}, c.nom), sites.length > 1 && sites.every(([, x]) => brut(x) === brut(c)) ? [el("span", { class: "doux" }, brut(c)), el("div", { class: "puces" }, el("span", { class: "doux" }, "Résoudre pour :"), sites.map(([p]) => el("a", { class: "puce", title: `Résoudre pour ${p.nom}`, href: `#/resoudre/${p.id}/${encodeURIComponent(`securite:${c.id}:${p.id}`)}` }, el("i", { style: { background: couleurSite(p) } }), p.nom)))]
          : el("ul", { class: "touches" }, sites.map(([p, x]) => el("li", {}, puceSite(p), el("span", { class: "doux" }, x.texte, " ", sites.length > 1 && el("a", { href: `#/resoudre/${p.id}/${encodeURIComponent(`securite:${c.id}:${p.id}`)}` }, "Résoudre"))))), el("p", { class: "correction" }, el("b", {}, "À faire "), c.corriger)), sites.length === 1 && resoudre(sites[0][0].id, `securite:${c.id}:${sites[0][0].id}`)))))] : []),
      ...ps.filter(p => !p.preuve).map(p => carte(null, el("div", { class: "ligne" }, el("p", {}, el("b", {}, p.nom), " : une partie seulement des points est vérifiée."), el("a", { href: `#/site/${p.id}/securite` }, "Tout vérifier")))),
      matrice(ps, modele));
  };
}
