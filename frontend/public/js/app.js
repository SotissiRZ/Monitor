// Démarrage, connexion, menu et navigation. Chaque page expose monter(zone, ...paramètres), qui rend sa fonction de mise à jour.
import { api, envoyer } from "./api.js";
import { annoncer, badge } from "./composants.js";
import { fermerCourbes } from "./courbes.js";
import { $, el, ms } from "./dom.js";
import { administration, cible, courriels, etat, reelles, situation, verdict } from "./etat.js";
import { brancherFiche, ouvrirFiche } from "./fiche.js";
import { icone } from "./icones.js";
import { afficherAccueil, jetonLien } from "./pages/accueil.js";
import { monter as apercu } from "./pages/apercu.js";
import { bienvenue } from "./pages/bienvenue.js";
import { monter as audience } from "./pages/audience.js";
import { monter as incidents } from "./pages/incidents.js";
import { monter as rapport } from "./pages/rapport.js";
import { monter as reglages } from "./pages/reglages.js";
import { monter as securite } from "./pages/securite.js";
import { monter as site } from "./pages/site.js";

const PAGES = { "": ["Vue d'ensemble", "apercu", apercu], audience: ["Visiteurs", "audience", audience], incidents: ["Incidents", "incidents", incidents], securite: ["Sécurité", "securite", securite], reglages: ["Réglages", "reglages", reglages] };
let maj = null, coupure = "";

const route = () => location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);

function menu(ouvert) {
  document.body.classList.toggle("menu-ouvert", ouvert);
  $("voile").hidden = !ouvert;
  $("ouvrir-menu").setAttribute("aria-expanded", String(ouvert));
}

function rendreMenu() {
  const [page, pid] = route(), pb = reelles().length, aFaire = [courriels(), ...administration().slice(1)].filter(b => b.ton === "critique").length;
  const lien = (cle, compteur) => el("a", { href: `#/${cle}`, "aria-current": page === cle ? "page" : null }, icone(PAGES[cle][1]), el("span", {}, PAGES[cle][0]),
    compteur > 0 && el("span", { class: "compteur", title: "À traiter" }, String(compteur)));
  $("menu-pages").replaceChildren(...[lien(""), lien("audience"), lien("incidents", pb), lien("securite"), lien("reglages", aFaire)].filter(Boolean));
  $("menu-sites").replaceChildren(...etat.donnees.plateformes.map(p => {
    const [ton, texte] = situation(p), s = cible(p, "site").dernier;
    return el("a", { href: `#/site/${p.id}`, "aria-current": ["site", "rapport"].includes(page) && pid === p.id ? "page" : null },
      el("i", { class: `voyant ${ton}`, role: "img", "aria-label": texte, title: texte }), el("span", {}, p.nom), el("span", { class: "doux" }, s?.ok ? ms(s.ms) : ""));
  }));
  $("mobile-titre").textContent = ["site", "rapport"].includes(page) ? etat.donnees.plateformes.find(p => p.id === pid)?.nom || "Monitor" : (PAGES[page] || PAGES[""])[0];
  const [ton, titre] = verdict();
  $("mobile-etat").replaceChildren(badge(ton, titre));
  if (page !== "rapport") document.title = `${pb ? `(${pb}) ` : ""}Monitor`;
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
  if (["site", "rapport"].includes(route()[0]) && !etat.donnees.plateformes.some(p => p.id === route()[1])) history.replaceState(null, "", "#/");
  const [page, ...reste] = route();
  fermerCourbes();
  menu(false);
  const zone = el("div", { class: "page" });
  $("contenu").replaceChildren(zone);
  maj = !etat.donnees.plateformes.length && page !== "reglages" ? bienvenue(zone) : page === "site" ? site(zone, ...reste) : page === "rapport" ? rapport(zone, ...reste) : (PAGES[page] || PAGES[""])[2](zone);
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
  $("theme").replaceChildren(icone(sombre ? "soleil" : "lune"), sombre ? "Clair" : "Sombre");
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
addEventListener("keydown", ev => { if (ev.key === "Escape") menu(false); });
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
