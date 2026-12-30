import { api } from "./api.js";
import { barreCourbes, fermerCourbes, heuresAffichees, ouvrirCourbes, rafraichirDirect } from "./courbes.js";
import { $, duree, el, heure, ms, pastille, pct, point, tableau } from "./dom.js";
import { brancherFiche, ouvrirFiche } from "./fiche.js";
import { tendance } from "./graphique.js";

let donnees = null, ouverte = null;

const ORDRE = ["critique", "haute", "moyenne", "info"];
const reelles = () => donnees.alertes.filter(a => a.gravite !== "info");

function verdict() {
  const d = donnees, pb = reelles(), z = $("verdict");
  const mesurees = d.plateformes.every(p => p.cibles.every(c => c.dernier));
  let ton = "ok", titre = "Tout fonctionne", sous = `${d.plateformes.length} site${d.plateformes.length > 1 ? "s surveillés" : " surveillé"} chaque minute.`;
  if (d.maintenant - d.dernier_cycle > 300) [ton, titre, sous] = ["critique", "La surveillance est bloquée", "Aucun contrôle depuis plus de 5 minutes : redémarrer le service."];
  else if (!d.internet) [ton, titre, sous] = ["moyenne", "Le moniteur n'a plus Internet", "L'état des plateformes est inconnu pour le moment."];
  else if (pb.length) {
    ton = ORDRE.find(g => pb.some(a => a.gravite === g));
    titre = pb.length === 1 ? "1 problème à traiter" : `${pb.length} problèmes à traiter`;
    sous = "Commencez par le premier de la liste.";
  } else if (!d.plateformes.length) [ton, titre, sous] = ["inconnu", "Aucun site surveillé", "Commencez par « Ajouter un site »."];
  else if (!mesurees) [ton, titre, sous] = ["inconnu", "Première vérification en cours", "Résultats dans moins d'une minute."];
  z.className = ton;
  z.replaceChildren(pastille(ton), el("div", {}, el("h1", {}, titre), el("div", { class: "doux" }, sous)));
  document.title = pb.length ? `(${pb.length}) ZSR Monitor` : "ZSR Monitor";
}

function carteAlerte(a) {
  return el("article", { class: `carte alerte ${a.gravite}` }, pastille(a.gravite), el("div", {},
    el("strong", {}, a.titre),
    el("p", { class: "doux" }, `${a.gravite === "info" ? "Conseil" : "Gravité " + a.gravite} · depuis ${duree(donnees.maintenant - a.debut)}${a.acquittee ? " · pris en charge" : ""}`),
    a.detail && el("p", {}, a.detail), a.action && el("p", {}, el("b", {}, "À faire : "), a.action)),
    a.gravite !== "info" && !a.acquittee && el("button", { title: "Arrête les rappels", onclick: async () => { await api(`/api/alertes/${a.id}/acquitter`, { method: "POST" }); charger(); } }, "Je m'en occupe"));
}

function rendreAlertes() {
  const pb = reelles().sort((a, b) => ORDRE.indexOf(a.gravite) - ORDRE.indexOf(b.gravite));
  const conseils = donnees.alertes.filter(a => a.gravite === "info");
  $("alertes").replaceChildren(...(pb.length ? [el("h2", {}, "À traiter"), ...pb.map(carteAlerte)] : []),
    ...(conseils.length ? [el("details", {}, el("summary", {}, `${conseils.length} conseil(s) d'amélioration`), ...conseils.map(carteAlerte))] : []));
}

function cartePlateforme(p) {
  const site = p.cibles.find(c => c.type === "site"), s = p.securite;
  const miennes = reelles().filter(a => a.plateforme === p.id);
  const enPanne = p.cibles.some(c => c.dernier && !c.dernier.ok);
  const ton = enPanne ? "critique" : ORDRE.find(g => miennes.some(a => a.gravite === g)) || (site.dernier ? "ok" : "inconnu");
  const jeune = c => c.depuis && donnees.maintenant - c.depuis < 29 * 86400;
  return el("article", { class: "carte" },
    el("div", { class: "ligne" }, el("h2", {}, el("a", { href: p.url, target: "_blank", rel: "noopener noreferrer" }, p.nom)),
      el("span", { class: "ligne" }, pastille(ton), { ok: "En ligne", inconnu: "En attente" }[ton] || (enPanne ? "En panne" : "À surveiller"))),
    el("div", { class: "chiffres" },
      el("div", {}, el("b", {}, ms(site.dernier?.ok ? site.dernier.ms : null)), el("span", { class: "doux" }, "réponse")),
      el("div", {}, el("b", {}, pct(site.h24.pct)), el("span", { class: "doux" }, "dispo. 24 h")),
      el("div", {}, el("b", {}, pct(site.j30.pct)), el("span", { class: "doux" }, jeune(site.j30) ? `depuis ${duree(donnees.maintenant - site.j30.depuis)}` : "dispo. 30 j"))),
    tendance(p.courbe, `Temps de réponse de ${p.nom} sur 24 h`),
    el("ul", { class: "points" },
      ...p.cibles.filter(c => c.type === "api").map(c => c.dernier ? point(c.dernier.ok ? "ok" : "critique", c.dernier.ok ? `API en ligne (${ms(c.dernier.ms)})` : `API : ${c.dernier.detail}`) : point("inconnu", "API : en attente")),
      p.certificat === null ? point("inconnu", "Certificat HTTPS : non vérifié") : point(p.certificat > 14 ? "ok" : "haute", `Certificat HTTPS : ${p.certificat} jours`),
      p.domaine === null ? point("inconnu", "Domaine : échéance inconnue") : point(p.domaine > 30 ? "ok" : "moyenne", `Domaine : ${p.domaine} jours`),
      !s ? point("inconnu", "Sécurité : non vérifiée") : s.expose.length || s.debug ? point("critique", "Fuite de données détectée")
        : point("ok", "Aucun fichier sensible exposé"),
      s && !s.cloudflare && point("info", "Pare-feu Cloudflare non actif"),
      p.railway ? point(p.source?.echecs ? "moyenne" : "ok", p.source?.echecs ? `Railway : ${p.source.erreur}` : `${p.visiteurs} visiteur(s) aujourd'hui`)
        : point("inconnu", "Visiteurs et ressources : Railway à brancher")),
    el("div", { class: "actions" }, el("button", { onclick: () => ouvrirFiche(p) }, "Modifier"), el("button", { "aria-expanded": ouverte === p.id, onclick: () => { ouverte = ouverte === p.id ? null : p.id; rendre(); rendreDetail(true); } }, ouverte === p.id ? "Masquer le détail" : "Voir le détail")));
}

async function rendreDetail(defiler) {
  const z = $("detail"), p = donnees.plateformes.find(x => x.id === ouverte);
  if (!p) { fermerCourbes(); z.hidden = true; return; }
  const courbes = el("div", { class: "grille courbes" }), tableaux = el("div", { class: "grille" });
  z.replaceChildren(el("h2", {}, p.nom), barreCourbes(() => rendreTableaux(p, tableaux)), courbes, tableaux);
  z.hidden = false;
  if (defiler) z.scrollIntoView({ behavior: "smooth", block: "start" });
  await Promise.all([ouvrirCourbes(courbes, p.id), rendreTableaux(p, tableaux)]);
}

async function rendreTableaux(p, z) {
  const d = await api(`/api/plateformes/${p.id}?heures=${heuresAffichees()}`);
  const bloc = (titre, contenu, classe = "") => el("div", { class: `carte ${classe}` }, el("h3", {}, titre), contenu);
  const vide = t => el("p", { class: "doux" }, t);
  const s = d.services.services, val = v => v === null ? "—" : `${Math.round(v)} %`;
  const total = Object.values(d.codes).reduce((a, b) => a + b, 0);
  const blocs = [];
  if (!p.railway) blocs.push(bloc("Visiteurs, ressources et attaques", el("div", {}, el("p", {}, "Ajoutez le jeton Railway de ce site pour remplir cette partie."), el("button", { onclick: () => ouvrirFiche(p) }, "Ajouter le jeton")), "large"));
  else blocs.push(
    bloc("Services", s.length ? tableau(["Service", "Processeur", "Mémoire", "Disque"], s.map(x => [x.nom, val(x.cpu), val(x.memoire), val(x.disque)])) : vide("En attente de la première collecte.")),
    bloc("Requêtes", total ? el("div", {}, tableau(["Réponse", "Nombre"], [["Réussies (2xx)", "2xx"], ["Redirections (3xx)", "3xx"], ["Refusées ou introuvables (4xx)", "4xx"], ["Erreurs serveur (5xx)", "5xx"]].map(([t, c]) => [t, (d.codes[c] || 0).toLocaleString("fr-FR")])),
      vide(`95 % des requêtes récentes en moins de ${ms(d.p95)}.${d.services.tronque ? " Trafic élevé : chiffres partiels." : ""}`)) : vide("Aucune requête relevée.")),
    bloc("Visiteurs par jour (estimation)", d.visiteurs.length ? tableau(["Jour", "Visiteurs"], d.visiteurs.slice(-14).reverse().map(v => [v.jour.split("-").reverse().join("/"), v.n])) : vide("Aucun visiteur relevé.")),
    bloc("Pages les plus vues", d.pages.length ? tableau(["Page", "Vues"], d.pages.map(v => [v.chemin, v.n])) : vide("Aucune page relevée.")),
    bloc("Activité suspecte (15 dernières minutes)", d.suspects.length ? tableau(["Adresse", "Type", "Exemple", "Nombre"], d.suspects.map(v => [v.ip, v.genre === "scan" ? "Recherche de failles" : "Échec de connexion", v.exemple, v.n])) : vide("Rien de suspect."), "large"));
  z.replaceChildren(...blocs);
}

function rendreBranchements() {
  const b = donnees.branchements, reste = [];
  if (!b.email) reste.push(["critique", "Aucune alerte ne peut vous parvenir", "Renseignez BREVO_API_KEY, ALERTE_EMAIL_DE et ALERTE_EMAIL_A."]);
  else if (b.envoi) reste.push(["critique", "Le dernier e-mail d'alerte n'est pas parti", b.envoi]);
  if (!b.stockage) reste.push(["critique", "Historique effacé à chaque déploiement", "Railway : ajoutez un volume monté sur /data."]);
  if (!b.signe_de_vie) reste.push(["moyenne", "Personne ne surveille le moniteur", "Créez un contrôle sur healthchecks.io et renseignez SIGNE_DE_VIE_URL."]);
  const sans = donnees.plateformes.filter(p => !p.railway).map(p => p.nom);
  if (sans.length) reste.push(["info", `Railway à brancher : ${sans.join(", ")}`, "Bouton « Modifier » du site, puis Options."]);
  $("branchements").replaceChildren(...(reste.length ? [el("h2", {}, "Reste à brancher"), el("div", { class: "carte" }, el("ul", { class: "points" },
    reste.map(([t, titre, aide]) => el("li", {}, pastille(t), el("span", {}, el("b", {}, titre), ". ", aide)))))] : []));
}

function rendreJournal() {
  const j = donnees.journal;
  $("journal").replaceChildren(el("h2", {}, "Historique (30 jours)"), el("div", { class: "carte" }, j.length
    ? tableau(["Événement", "Début", "Durée"], j.map(a => [a.titre, heure(a.debut, true), a.fin === a.debut ? "—" : duree(a.fin - a.debut)]))
    : el("p", { class: "doux" }, "Aucun incident terminé.")));
}

function rendre() {
  $("maj").textContent = `Mis à jour à ${heure(donnees.maintenant)}`;
  verdict(); rendreAlertes(); rendreBranchements(); rendreJournal();
  $("plateformes").replaceChildren(...donnees.plateformes.map(cartePlateforme));
}

async function charger() {
  try {
    donnees = await api("/api/etat");
    $("connexion").hidden = true; $("app").hidden = false;
    const conseilsOuverts = $("alertes").querySelector("details")?.open;
    rendre();
    if (ouverte && !donnees.plateformes.some(p => p.id === ouverte)) { ouverte = null; rendreDetail(); }
    rafraichirDirect();
    if (conseilsOuverts && $("alertes").querySelector("details")) $("alertes").querySelector("details").open = true;
  } catch (e) { if (donnees) $("maj").textContent = `Données figées : ${e.message}`; }
}

$("connexion").addEventListener("submit", async ev => {
  ev.preventDefault();
  try {
    await api("/api/connexion", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mot_de_passe: $("mdp").value }) });
    $("mdp").value = ""; $("erreur").textContent = ""; charger();
  } catch (e) { $("erreur").textContent = e.message; }
});
$("sortir").addEventListener("click", async () => { await api("/api/deconnexion", { method: "POST" }); location.reload(); });
$("tester").addEventListener("click", async ev => {
  const b = ev.currentTarget; b.disabled = true;
  try { await api("/api/test-alerte", { method: "POST" }); b.textContent = "Message envoyé ✓"; } catch (e) { alert(e.message); }
  b.disabled = false; setTimeout(() => { b.textContent = "Tester les alertes"; }, 4000);
});
brancherFiche(async () => { await charger(); if (ouverte) rendreDetail(); });
$("ajouter").addEventListener("click", () => ouvrirFiche(null));
charger();
setInterval(() => { if (!$("app").hidden && !document.hidden) charger(); }, 30000);
document.addEventListener("visibilitychange", () => { if (!document.hidden && !$("app").hidden) charger(); });
