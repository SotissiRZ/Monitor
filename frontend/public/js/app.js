// Démarrage, connexion, menu et navigation. Chaque page expose monter(zone, ...paramètres), qui rend sa fonction de mise à jour.
import { api, envoyer } from "./api.js";
import { annoncer, avatar, badge } from "./composants.js";
import { fermerCourbes } from "./courbes.js";
import { $, duree, el, ms, pastille, pct, pluriel } from "./dom.js";
import { GRAVITES, administration, chiffres, cible, courriels, etat, reelles, situation, verdict } from "./etat.js";
import { brancherFiche, ouvrirFiche } from "./fiche.js";
import { icone } from "./icones.js";
import { afficherAccueil, jetonLien } from "./pages/accueil.js";
import { monter as apercu } from "./pages/apercu.js";
import { bienvenue } from "./pages/bienvenue.js";
import { monter as audience } from "./pages/audience.js";
import { monter as guides } from "./pages/guides.js";
import { monter as incidents } from "./pages/incidents.js";
import { monter as profil } from "./pages/profil.js";
import { monter as rapport } from "./pages/rapport.js";
import { monter as reglages } from "./pages/reglages.js";
import { monter as resoudre } from "./pages/resoudre.js";
import { monter as securite } from "./pages/securite.js";
import { monter as site } from "./pages/site.js";

const PAGES = { "": ["Vue d'ensemble", "apercu", apercu], audience: ["Visiteurs", "audience", audience], incidents: ["Incidents", "incidents", incidents], securite: ["Sécurité", "securite", securite], guides: ["Que faire si…", "aide", guides], reglages: ["Réglages", "reglages", reglages], profil: ["Mon profil", "", profil] };
let maj = null, coupure = "";

const route = () => location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);

function menu(ouvert) {
  document.body.classList.toggle("menu-ouvert", ouvert);
  $("voile").hidden = !ouvert;
  $("ouvrir-menu").setAttribute("aria-expanded", String(ouvert));
}

// Volets de la barre du haut : un seul ouvert à la fois, aucun si `nom` est vide.
const VOLETS = ["notifs", "compte"];
function volet(nom) {
  for (const v of VOLETS) {
    $(`${v}-menu`).hidden = v !== nom;
    $(`ouvrir-${v}`).setAttribute("aria-expanded", String(v === nom));
  }
}

// Cloche : les problèmes des sites, puis les réglages indispensables qui manquent.
// Seul le nouveau est compté et listé : ouvrir la liste marque tout comme vu, sur cet appareil, et une notification vue n'y revient plus.
// Le problème reste dans « Incidents ». S'il s'aggrave, il redevient nouveau.
let montrees = [];
function rendreCloche() {
  const lignes = [
    ...reelles().map(a => [a.gravite, a.titre, `${GRAVITES[a.gravite]} · depuis ${duree(etat.donnees.maintenant - a.debut)}`, `#/resoudre/${a.plateforme}/${encodeURIComponent(a.cle)}`, `${a.id}:${a.gravite}`]),
    ...[{ nom: "Alertes par e-mail", ...courriels() }, ...administration().slice(1)].filter(b => b.ton === "critique").map(b => ["moyenne", b.nom, b.texte, "#/reglages", b.nom])];
  const cles = lignes.map(l => l[4]), connues = JSON.parse(localStorage.getItem("vues") || "[]");
  const ouverte = !$("notifs-menu").hidden, vues = ouverte ? cles : connues.filter(c => cles.includes(c)), neuves = cles.length - vues.length;
  if (ouverte) montrees = cles.filter(c => montrees.includes(c) || !connues.includes(c));
  const liste = lignes.filter(l => montrees.includes(l[4])), restent = reelles().length;
  localStorage.setItem("vues", JSON.stringify(vues));
  $("ouvrir-notifs").setAttribute("aria-label", neuves ? `Notifications : ${neuves} à voir` : "Notifications");
  $("ouvrir-notifs").replaceChildren(...[icone("cloche"), neuves > 0 && el("span", { class: "compteur" }, neuves > 9 ? "9+" : String(neuves))].filter(Boolean));
  $("notifs-menu").replaceChildren(el("p", {}, el("strong", {}, "Notifications")), ...(liste.length
    ? liste.map(([ton, titre, texte, href]) => el("a", { href }, pastille(ton), el("span", {}, el("strong", {}, titre), el("small", {}, texte))))
    : [el("p", { class: "rien" }, pastille("ok"), restent ? "Rien de nouveau." : "Rien à signaler.")]),
    ...(restent ? [el("a", { class: "tout", href: "#/incidents" }, pluriel(restent, "problème encore ouvert", "problèmes encore ouverts"))] : []));
}

function rendreMenu() {
  const [page, pid] = route(), pb = reelles().length;
  const lien = (cle, compteur) => el("a", { href: `#/${cle}`, "aria-current": page === cle ? "page" : null }, icone(PAGES[cle][1]), el("span", {}, PAGES[cle][0]),
    compteur > 0 && el("span", { class: "compteur", title: "À traiter" }, String(compteur)));
  $("menu-pages").replaceChildren(...[lien(""), lien("audience"), lien("incidents", pb), lien("securite"), lien("guides")].filter(Boolean));
  $("menu-sites").replaceChildren(...etat.donnees.plateformes.map(p => {
    const [ton, texte] = situation(p), s = cible(p, "site").dernier;
    return el("a", { href: `#/site/${p.id}`, "aria-current": ["site", "rapport", "resoudre"].includes(page) && pid === p.id ? "page" : null },
      el("i", { class: `voyant ${ton}`, role: "img", "aria-label": texte, title: texte }), el("span", {}, p.nom), el("span", { class: "doux" }, s?.ok ? ms(s.ms) : ""));
  }));
  const { prenom, nom, email } = etat.donnees.compte;
  rendreCloche();
  $("ouvrir-compte").replaceChildren(avatar(etat.donnees.compte));
  $("compte-qui").replaceChildren(avatar(etat.donnees.compte, "moyen"), el("span", {}, el("strong", {}, nom ? `${prenom} ${nom}` : email), nom && el("small", {}, email)));
  for (const [cle, nomPage, ico] of [["profil", "Mon profil", "personne"], ["reglages", "Réglages", "reglages"]]) {
    $(cle).setAttribute("aria-current", page === cle ? "page" : "false");
    $(cle).replaceChildren(icone(ico), el("span", {}, nomPage));
  }
  $("mobile-titre").textContent = ["site", "rapport", "resoudre"].includes(page) ? etat.donnees.plateformes.find(p => p.id === pid)?.nom || "Monitor" : (PAGES[page] || PAGES[""])[0];
  rendrePied();
  const [ton, titre] = verdict();
  $("mobile-etat").replaceChildren(badge(ton, titre));
  if (page !== "rapport") document.title = `${pb ? `(${pb}) ` : ""}Monitor`;
}

// Bas de page : les mêmes chiffres que la vue d'ensemble, visibles partout. Sur téléphone, seuls les trois premiers restent.
function rendrePied() {
  const { sites: n, enLigne, problemes, dispo, vitesse } = chiffres();
  const chiffre = (valeur, texte, ton, href) => el(href ? "a" : "span", { href: href || null }, ton && el("i", { class: `voyant ${ton}` }), el("b", {}, valeur), ` ${texte}`);
  $("chiffres").replaceChildren(chiffre(String(n), n > 1 ? "sites surveillés" : "site surveillé"), ...(n ? [
    chiffre(`${enLigne}/${n}`, "en ligne", enLigne === n ? "ok" : "critique"),
    chiffre(String(problemes), problemes > 1 ? "problèmes" : "problème", problemes ? reelles()[0].gravite : "ok", "#/incidents"),
    chiffre(pct(dispo), "du temps en ligne sur 24 h"), chiffre(ms(vitesse), "de vitesse moyenne")] : []));
}

function rendreDirect() {
  if (!etat.donnees) return;
  const age = Math.max(0, Math.round(Date.now() / 1000 - etat.donnees.dernier_cycle));
  $("direct").className = coupure || age > 300 ? "critique" : "ok";
  $("direct").replaceChildren(el("i", { class: "voyant" }), coupure || (age < 120 ? `Vérifié il y a ${age} s` : `Vérifié il y a ${Math.floor(age / 60)} min`));
}

function naviguer() {
  if (!etat.donnees) return;
  // Adresse d'un site supprimé ou d'un autre compte (après « Quitter » puis une inscription) : retour à l'accueil.
  if (["site", "rapport", "resoudre"].includes(route()[0]) && !etat.donnees.plateformes.some(p => p.id === route()[1])) history.replaceState(null, "", "#/");
  const [page, ...reste] = route();
  fermerCourbes();
  menu(false); volet();
  const zone = el("div", { class: "page" });
  $("contenu").replaceChildren(zone);
  maj = !etat.donnees.plateformes.length && !["reglages", "profil", "guides"].includes(page) ? bienvenue(zone) : page === "site" ? site(zone, ...reste) : page === "rapport" ? rapport(zone, ...reste) : page === "resoudre" ? resoudre(zone, ...reste) : (PAGES[page] || PAGES[""])[2](zone, ...reste);
  maj(true);
  rendreMenu();
}

async function charger() {
  try {
    const premier = !etat.donnees;
    etat.donnees = await api("/api/etat");
    coupure = "";
    $("accueil").hidden = true; $("app").hidden = false;
    if (premier || !maj) naviguer(); else { rendreMenu(); maj(false); }
  } catch (e) {
    if (e.statut === 401) return;
    if (!etat.donnees && $("app").hidden) {  // premier chargement : ne pas laisser une page blanche
      $("accueil").hidden = false;
      $("accueil").replaceChildren(el("section", { class: "carte vide" }, el("strong", {}, "Monitor ne répond pas pour le moment"), el("span", { class: "doux" }, "Nouvel essai automatique dans quelques secondes.")));
      setTimeout(charger, 5000);
      return;
    }
    coupure = "Connexion perdue, données figées";
  }
  rendreDirect();
}
etat.recharger = charger;

function theme(change) {
  const racine = document.documentElement;
  if (change) {
    racine.dataset.theme = racine.dataset.theme === "sombre" ? "clair" : "sombre";
    localStorage.setItem("theme", racine.dataset.theme);
    dispatchEvent(new Event("theme"));
  }
  const sombre = racine.dataset.theme === "sombre";
  $("theme").replaceChildren(icone(sombre ? "soleil" : "lune"), sombre ? "Thème clair" : "Thème sombre");
}

addEventListener("deconnecte", () => {
  etat.donnees = null; maj = null;
  fermerCourbes();
  if ($("dialogue").open) $("dialogue").close();
  if (!$("accueil").querySelector("form")) afficherAccueil(charger);
});
$("sortir").replaceChildren(icone("sortie"), "Quitter");
$("sortir").addEventListener("click", async () => { await envoyer("POST", "/api/deconnexion"); location.reload(); });
$("theme").addEventListener("click", () => theme(true));
$("ajouter").append(icone("plus"));
$("ajouter").addEventListener("click", () => ouvrirFiche(null));
$("ouvrir-menu").append(icone("menu"));
$("ouvrir-menu").addEventListener("click", () => menu(!document.body.classList.contains("menu-ouvert")));
$("voile").addEventListener("click", () => menu(false));
$("menu").addEventListener("click", ev => { if (ev.target.closest("a")) menu(false); });
addEventListener("keydown", ev => { if (ev.key !== "Escape") return; menu(false); const v = VOLETS.find(n => !$(`${n}-menu`).hidden); if (v) { volet(); $(`ouvrir-${v}`).focus(); } });
for (const v of VOLETS) {
  $(`ouvrir-${v}`).addEventListener("click", () => { montrees = []; volet($(`${v}-menu`).hidden && v); rendreCloche(); });
  $(`${v}-menu`).addEventListener("click", ev => { if (ev.target.closest("a")) volet(); });
}
document.addEventListener("pointerdown", ev => { if (!ev.target.closest(".deroulant")) volet(); });
addEventListener("hashchange", () => {
  if (location.hash === "#contenu") return;
  if (jetonLien()) { afficherAccueil(charger); return; }
  naviguer(); scrollTo(0, 0); $("contenu").focus({ preventScroll: true });
});
brancherFiche(async pid => {
  await charger();
  annoncer(pid ? "Site enregistré." : "Site supprimé.");
  const vers = pid ? `#/site/${pid}` : "#/";
  if (location.hash === vers) naviguer(); else location.hash = vers;
});
theme(false);
if (jetonLien()) afficherAccueil(charger); else charger();
setInterval(() => { if (!$("app").hidden && !document.hidden) charger(); }, 30000);
setInterval(rendreDirect, 1000);
document.addEventListener("visibilitychange", () => { if (!document.hidden && !$("app").hidden) charger(); });
