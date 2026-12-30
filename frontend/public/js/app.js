// Démarrage, connexion, menu et navigation. Chaque page expose monter(zone, ...paramètres), qui rend sa fonction de mise à jour.
import { api, envoyer } from "./api.js";
import { annoncer, badge } from "./composants.js";
import { fermerCourbes } from "./courbes.js";
import { $, el, ms } from "./dom.js";
import { branchements, cible, etat, reelles, situation, verdict } from "./etat.js";
import { brancherFiche, ouvrirFiche } from "./fiche.js";
import { icone } from "./icones.js";
import { monter as apercu } from "./pages/apercu.js";
import { monter as audience } from "./pages/audience.js";
import { monter as incidents } from "./pages/incidents.js";
import { monter as reglages } from "./pages/reglages.js";
import { monter as securite } from "./pages/securite.js";
import { monter as site } from "./pages/site.js";

const PAGES = { "": ["Vue d'ensemble", "apercu", apercu], audience: ["Utilisateurs et trafic", "audience", audience], incidents: ["Incidents", "incidents", incidents], securite: ["Sécurité", "securite", securite], reglages: ["Réglages", "reglages", reglages] };
let maj = null, coupure = "";

const route = () => location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);

function menu(ouvert) {
  document.body.classList.toggle("menu-ouvert", ouvert);
  $("voile").hidden = !ouvert;
  $("ouvrir-menu").setAttribute("aria-expanded", String(ouvert));
}

function rendreMenu() {
  const [page, pid] = route(), pb = reelles().length, aFaire = branchements().filter(b => b.ton === "critique").length;
  const lien = (cle, compteur) => el("a", { href: `#/${cle}`, "aria-current": page === cle ? "page" : null }, icone(PAGES[cle][1]), el("span", {}, PAGES[cle][0]),
    compteur > 0 && el("span", { class: "compteur", title: "À traiter" }, String(compteur)));
  $("menu-pages").replaceChildren(lien(""), lien("audience"), lien("incidents", pb), lien("securite"), lien("reglages", aFaire));
  $("menu-sites").replaceChildren(...etat.donnees.plateformes.map(p => {
    const [ton, texte] = situation(p), s = cible(p, "site").dernier;
    return el("a", { href: `#/site/${p.id}`, "aria-current": page === "site" && pid === p.id ? "page" : null },
      el("i", { class: `voyant ${ton}`, role: "img", "aria-label": texte, title: texte }), el("span", {}, p.nom), el("span", { class: "doux" }, s?.ok ? ms(s.ms) : ""));
  }));
  const [ton, titre] = verdict();
  $("mobile-etat").replaceChildren(badge(ton, titre));
  document.title = `${pb ? `(${pb}) ` : ""}Monitor`;
}

function rendreDirect() {
  if (!etat.donnees) return;
  const age = Math.max(0, Math.round(Date.now() / 1000 - etat.donnees.dernier_cycle));
  $("direct").className = coupure || age > 300 ? "critique" : "ok";
  $("direct").replaceChildren(el("i", { class: "voyant" }), coupure || (age < 120 ? `Dernier contrôle il y a ${age} s` : `Dernier contrôle il y a ${Math.floor(age / 60)} min`));
}

function naviguer() {
  if (!etat.donnees) return;
  const [page, ...reste] = route();
  fermerCourbes();
  menu(false);
  const zone = el("div", { class: "page" });
  $("contenu").replaceChildren(zone);
  maj = page === "site" ? site(zone, ...reste) : (PAGES[page] || PAGES[""])[2](zone);
  maj(true);
  rendreMenu();
}

async function charger() {
  try {
    const premier = !etat.donnees;
    etat.donnees = await api("/api/etat");
    coupure = "";
    $("connexion").hidden = true; $("app").hidden = false;
    if (premier || !maj) naviguer(); else { rendreMenu(); maj(false); }
  } catch (e) { coupure = "Connexion perdue, données figées"; }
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

$("connexion").addEventListener("submit", async ev => {
  ev.preventDefault();
  try {
    await envoyer("POST", "/api/connexion", { mot_de_passe: $("mdp").value });
    $("mdp").value = ""; $("erreur").textContent = ""; charger();
  } catch (e) { $("erreur").textContent = e.message; }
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
  naviguer(); scrollTo(0, 0); $("contenu").focus({ preventScroll: true });
});
brancherFiche(async pid => {
  await charger();
  annoncer(pid ? "Site enregistré." : "Site supprimé.");
  const vers = pid ? `#/site/${pid}` : "#/";
  if (location.hash === vers) naviguer(); else location.hash = vers;
});
theme(false);
charger();
setInterval(() => { if (!$("app").hidden && !document.hidden) charger(); }, 30000);
setInterval(rendreDirect, 1000);
document.addEventListener("visibilitychange", () => { if (!document.hidden && !$("app").hidden) charger(); });
