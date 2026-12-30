// Rapport d'une page à remettre à un client ou à un prospect. L'impression du navigateur en fait un PDF.
import { api, envoyer } from "../api.js";
import { anneau, annoncer, entete, segments, vide } from "../composants.js";
import { duree, el, ms, pastille, pct, pluriel } from "../dom.js";
import { etat, GRAVITES, ORDRE } from "../etat.js";
import { icone } from "../icones.js";
import { tonNote } from "./securite.js";

const MAXIMUM = 5;  // au-delà, le lecteur ne sait plus par quoi commencer
const jour = ts => new Date(ts * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" });
const chiffre = (valeur, nom) => el("div", {}, el("b", {}, valeur), el("span", {}, nom));
const joli = url => url.replace(/^https:\/\/|\/$/g, "");
let genre = "audit";

function avis(note, dangers) {
  if (dangers) return "Votre site a un problème sérieux à régler sans attendre.";
  return note >= 90 ? "Votre site est bien protégé." : note >= 70 ? "Votre site fonctionne, mais sa protection est incomplète." : "Votre site est mal protégé.";
}

const probleme = c => el("li", {}, pastille(c.ton), el("div", {}, el("strong", {}, c.nom), el("em", { class: c.ton }, GRAVITES[c.ton]), el("p", {}, c.texte.replace(" (dernier résultat connu)", "")), c.corriger && el("p", {}, el("b", {}, "À faire : "), c.corriger)));

function feuille(p, r, visiteurs) {
  const compte = etat.donnees.compte, { note, controles } = p.securite;
  const pb = controles.filter(c => ORDRE.includes(c.ton)).sort((a, b) => ORDRE.indexOf(a.ton) - ORDRE.indexOf(b.ton)), bons = controles.filter(c => c.ton === "ok" && !/ \d+ j$/.test(` ${c.court}`));  // les échéances ont déjà leur chiffre en haut
  const dangers = pb.some(c => ["critique", "haute"].includes(c.ton));
  const page = p.cibles.find(c => c.type === "site").dernier;
  const echeances = [[p.certificat, "du certificat du cadenas"], [p.domaine, "du nom de domaine"]].filter(e => e[0] !== null);
  const auteur = compte.entreprise || "Monitor";
  const haut = el("header", {}, el("strong", {}, auteur), el("span", {}, jour(r.fin)));
  const bas = el("footer", {}, el("p", {}, el("b", {}, genre === "audit" ? "Voulez-vous que nous nous en occupions ? " : "Une question sur ce rapport ? "), compte.contact ? `${auteur}, ${compte.contact}` : auteur),
    el("small", {}, `Vérifications faites de l'extérieur, comme un visiteur.${p.preuve ? "" : " Contrôles de base seulement : une vérification complète demande votre accord."} Elles ne remplacent pas un audit de sécurité approfondi.`));
  const aFaire = pb.length ? [el("h2", {}, genre === "audit" ? "Ce que nous corrigerions en premier" : "Ce qui reste à améliorer"), el("ul", { class: "problemes" }, pb.slice(0, MAXIMUM).map(probleme)),
    pb.length > MAXIMUM && el("p", {}, `Et ${pluriel(pb.length - MAXIMUM, "autre point", "autres points")} de moindre importance.`)] : [];

  if (genre === "audit") return [haut, el("p", { class: "sur-titre" }, "Bilan de votre site"), el("h1", {}, joli(p.url)),
    el("section", { class: "verdict" }, anneau(note, tonNote(note)), el("div", {}, el("strong", {}, avis(note, dangers)), el("p", {}, `${pluriel(controles.filter(c => c.ton !== "inconnu").length, "point vérifié", "points vérifiés")}, ${pb.length} à améliorer.`))),
    el("div", { class: "chiffres" }, chiffre(page?.ok && !page.detail ? ms(page.ms) : "—", "pour ouvrir la page"), ...echeances.map(([j, nom]) => chiffre(`${j} jours`, `avant la fin ${nom}`))),
    ...aFaire, bons.length > 0 && el("h2", {}, "Ce qui est déjà bien"), el("ul", { class: "bien" }, bons.map(c => el("li", {}, pastille("ok"), `${c.nom} : ${c.court.toLowerCase()}`))), bas];

  const court = r.fin - r.debut < 28 * 86400, coupe = r.pannes.reduce((a, x) => a + (x.fin || r.fin) - x.debut, 0);
  return [haut, el("p", { class: "sur-titre" }, court ? `Rapport de suivi, depuis le ${jour(r.debut)}` : "Rapport de suivi, 30 derniers jours"), el("h1", {}, p.nom),
    el("section", { class: "verdict" }, anneau(note, tonNote(note)), el("div", {}, el("strong", {}, r.pannes.length ? `${pluriel(r.pannes.length, "panne")}, ${duree(coupe)} au total.` : "Aucune panne sur la période."),
      el("p", {}, `${pluriel(r.verifications, "vérification faite", "vérifications faites")}. ${r.signales ? `${pluriel(r.signales, "problème signalé", "problèmes signalés")}, dont ${r.regles} réglé${r.regles > 1 ? "s" : ""}.` : "Aucun problème signalé."}`))),
    el("div", { class: "chiffres" }, chiffre(pct(r.en_ligne), "du temps en ligne"), chiffre(ms(r.vitesse), "pour répondre, en général"),
      r.attaques !== null && chiffre(r.attaques.toLocaleString("fr-FR"), "tentatives suspectes repérées"), visiteurs > 0 && chiffre(visiteurs.toLocaleString("fr-FR"), "visites estimées")),
    r.pannes.length > 0 && [el("h2", {}, "Les pannes"), el("ul", { class: "bien" }, r.pannes.slice(-MAXIMUM).map(x => el("li", {}, pastille("critique"), `${jour(x.debut)} : ${x.fin ? duree(x.fin - x.debut) : "en cours"}, ${x.detail.split(" — ")[0]}`)))],
    p.pages.length > 0 && [el("h2", {}, "Vos pages importantes"), el("ul", { class: "bien" }, p.pages.map(x => el("li", {}, pastille(x.dernier?.ok ? "ok" : "critique"), `${x.nom} : ${pct(x.h24.pct)} du temps en ligne sur 24 h`)))],
    ...aFaire, echeances.length > 0 && [el("h2", {}, "Prochaines échéances"), el("ul", { class: "bien" }, echeances.map(([j, nom]) => el("li", {}, pastille(j <= 30 ? "moyenne" : "ok"), `Fin ${nom} dans ${j} jours`)))], bas];
}

export function monter(z, pid) {
  const trouver = () => etat.donnees.plateformes.find(p => p.id === pid), papier = el("article", { class: "feuille" }), compte = etat.donnees.compte;
  let r = null, visiteurs = 0;
  const choix = [["audit", "Bilan pour un prospect"], ["suivi", "Suivi pour un client"]].map(([cle, nom]) => el("button", { onclick: () => { genre = cle; dessiner(); } }, nom));
  const imprimer = el("button", { class: "principal", onclick: () => print() }, icone("telecharger"), "Enregistrer en PDF");
  const champ = (nom, cle, exemple) => el("label", {}, nom, el("input", { name: cle, maxlength: 100, value: compte[cle] || "", placeholder: exemple }));
  const signature = el("form", { class: "champs en-ligne", onsubmit: async ev => {
    ev.preventDefault();
    try { const v = Object.fromEntries(new FormData(signature)); await envoyer("PUT", "/api/compte", v); Object.assign(etat.donnees.compte, v); dessiner(); annoncer("Le rapport est à votre nom."); } catch (e) { annoncer(e.message, "critique"); }
  } }, champ("Votre entreprise", "entreprise", "Nom affiché en haut"), champ("Comment vous joindre", "contact", "Téléphone ou WhatsApp, e-mail"), el("div", { class: "groupe" }, el("button", {}, "Enregistrer")));

  function dessiner() {
    const p = trouver();
    choix.forEach((b, i) => b.setAttribute("aria-pressed", String((i === 0) === (genre === "audit"))));
    const pret = p && r && p.securite.note !== null && r.debut;
    imprimer.disabled = !pret;
    papier.replaceChildren(...(pret ? feuille(p, r, visiteurs).flat().filter(Boolean) : [vide("inconnu", "Le rapport se prépare", "La première vérification du site prend une minute environ.")]));
  }
  z.replaceChildren(entete("Rapport", "Une page claire, à envoyer par WhatsApp ou par e-mail.", el("a", { class: "bouton", href: `#/site/${pid}` }, "Retour au site"), imprimer),
    el("section", { class: "carte sans-papier" }, segments("Type de rapport", ...choix), signature), papier);
  return async () => {
    if (!trouver()) { location.hash = "#/"; return; }
    document.title = `Rapport ${trouver().nom}`;  // nom proposé pour le fichier PDF
    try {
      const [chiffres, d] = await Promise.all([api(`/api/plateformes/${pid}/rapport`), api(`/api/plateformes/${pid}?heures=720`)]);
      r = chiffres; visiteurs = d.visiteurs.reduce((a, v) => a + v.n, 0);
    } catch (e) { if (!r) annoncer(e.message, "critique"); }
    if (papier.isConnected) dessiner();
  };
}
