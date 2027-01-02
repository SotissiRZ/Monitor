// Morceaux d'interface communs à plusieurs pages.
import { envoyer } from "./api.js";
import { $, duree, el, heure, pastille, pct } from "./dom.js";
import { etat, GRAVITES } from "./etat.js";
import { ouvrirFiche } from "./fiche.js";
import { placerBulle } from "./graphique.js";
import { guideDe } from "./guides.js";
import { icone } from "./icones.js";

// Champ de mot de passe avec un œil pour vérifier ce qu'on tape.
export function motDePasse(attrs) {
  const champ = el("input", { type: "password", required: "", maxlength: 200, ...attrs });
  const oeil = el("button", { type: "button", class: "oeil", onclick: () => { montrer(champ.type === "password"); champ.focus(); } });
  function montrer(visible) {
    champ.type = visible ? "text" : "password";
    const texte = visible ? "Cacher le mot de passe" : "Voir le mot de passe";
    oeil.replaceChildren(icone(visible ? "oeilBarre" : "oeil")); oeil.title = texte; oeil.setAttribute("aria-label", texte);
  }
  montrer(false);
  return el("div", { class: "secret" }, champ, oeil);
}

export const badge = (ton, texte) => el("span", { class: `badge ${ton}` }, el("i", {}), texte);
// Chaque site garde partout la couleur de sa courbe ; au-delà de huit, teinte neutre.
export const couleurSite = p => { const i = etat.donnees.plateformes.findIndex(x => x.id === p.id); return i >= 0 && i < 8 ? `var(--s${i + 1})` : "var(--axe)"; };
export const monogramme = p => el("span", { class: "mono", "aria-hidden": "true", style: { background: `color-mix(in srgb, ${couleurSite(p)} 16%, var(--carte))`, boxShadow: `inset 0 0 0 1px color-mix(in srgb, ${couleurSite(p)} 45%, var(--carte))` } }, p.nom.split(/\s+/).slice(0, 2).map(m => m[0]).join("").toUpperCase());
export const carte = (titre, contenu, classe = "", outils = null) =>
  el("section", { class: `carte ${classe}` }, titre && el("div", { class: "ligne" }, el("h2", {}, titre), outils), contenu);
export const vide = (ton, titre, texte) => el("div", { class: "vide" }, pastille(ton), el("strong", {}, titre), texte && el("span", { class: "doux" }, texte));
export const puceSite = p => el("a", { class: "puce", href: `#/site/${p.id}` }, el("i", { style: { background: couleurSite(p) } }), p.nom);
export const segments = (libelle, ...boutons) => el("div", { class: "segments", role: "group", "aria-label": libelle }, boutons);
export const entete = (titre, sous, ...outils) => el("div", { class: "entete fixe" }, el("div", {}, el("h1", {}, titre), sous && el("p", { class: "doux" }, sous)), el("div", { class: "groupe" }, outils));

export const indicateur = (nom, valeur, detail, ton = "", lien = null) => el(lien ? "a" : "div", { class: `indicateur ${ton}`, href: lien },
  el("span", { class: "nom" }, nom), el("b", {}, valeur), el("span", { class: "doux" }, detail));

// Une case par heure ou par jour : la forme se lit d'un coup d'œil, le chiffre exact au survol.
export function barreDispo(tranches, libelle, parJour) {
  const ton = v => v === null ? "" : v >= 99.9 ? "ok" : v >= 95 ? "moyenne" : "critique";
  const mesurees = tranches.filter(t => t.pct !== null);
  const texte = mesurees.length ? `${libelle} : au plus bas ${pct(Math.min(...mesurees.map(t => t.pct)))}` : `${libelle} : pas encore de mesure`;
  return el("div", { class: "dispo", role: "img", "aria-label": texte, onpointerleave: () => { $("bulle").hidden = true; } }, tranches.map(t => el("i", {
    class: ton(t.pct),
    onpointermove: ev => placerBulle(ev.clientX, ev.clientY, [
      `${parJour ? new Date(t.ts * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "long" }) : heure(t.ts, true)} : ${t.pct === null ? "pas de mesure" : pct(t.pct)}`]),
  })));
}

// Ouvre les étapes propres à ce problème. Rien si aucun guide n'existe.
export const resoudre = (pid, cle) => guideDe(cle) && el("a", { class: "bouton resoudre", href: `#/resoudre/${pid}/${encodeURIComponent(cle)}` }, "Résoudre");

const phrase = t => t[0].toUpperCase() + t.slice(1);
// Verdict de l'analyste : sa couleur vient du verdict, pas de la gravité de l'alerte.
const TON_ANALYSE = { benin: "ok", soft: "info", danger: "critique", bourrage: "haute" };
const blocAnalyse = v => el("div", { class: `encadre-analyse ${TON_ANALYSE[v.categorie] || "info"}` }, pastille(TON_ANALYSE[v.categorie] || "info"),
  el("div", {}, el("span", { class: "etiquette" }, "Analyse de Monitor"), el("b", { class: "titre" }, v.titre),
    el("p", { class: "doux" }, v.recit || v.explication), el("p", { class: "conseil" }, el("b", {}, "À faire "), v.action)));

export function carteAlerte(a) {
  return el("article", { class: `alerte ${a.gravite}` }, pastille(a.gravite), el("div", {},
    el("strong", {}, a.titre),
    el("p", { class: "doux" }, `${GRAVITES[a.gravite]} · depuis ${duree(etat.donnees.maintenant - a.debut)}${a.acquittee ? " · pris en charge" : ""}`),
    a.detail && el("p", { class: "doux" }, phrase(a.detail)),
    a.analyse && blocAnalyse(a.analyse),
    !a.analyse && a.action && el("p", { class: "correction" }, el("b", {}, "À faire "), a.action)),
    el("div", { class: "groupe" }, resoudre(a.plateforme, a.cle), a.gravite !== "info" && !a.acquittee && el("button", { title: "Arrête les rappels par e-mail", onclick: async () => {
      await envoyer("POST", `/api/alertes/${a.id}/acquitter`); etat.recharger();
    } }, "Je m'en occupe")));
}

// Historique compact : l'heure, ce qui s'est passé, la durée.
export const ligneHistorique = a => el("li", {}, el("time", { class: "doux" }, heure(a.debut)), a.cle.startsWith("version:") ? el("span", { class: "pastille info" }, icone("envoi")) : pastille(a.gravite === "info" ? "info" : "ok"),
  el("div", {}, el("strong", {}, a.titre), a.detail && el("span", { class: "doux" }, phrase(a.detail))),
  a.fin > a.debut && el("span", { class: "duree" }, duree(a.fin - a.debut)));
export function historique(liste) {
  const parJour = Map.groupBy(liste, a => new Date(a.debut * 1000).toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" }));
  return [...parJour].map(([jour, l]) => el("div", { class: "jour" }, el("h3", {}, phrase(jour)), el("ul", { class: "journal" }, l.map(ligneHistorique))));
}

// Note sur 100 en anneau.
export const anneau = (n, ton) => el("div", { class: `anneau ${ton}`, role: "img", "aria-label": n === null ? "Note en attente" : `Note ${n} sur 100` },
  el("svg", { viewBox: "0 0 72 72" }, el("circle", { cx: 36, cy: 36, r: 31 }), n !== null && el("circle", { class: "arc", cx: 36, cy: 36, r: 31, pathLength: 100, "stroke-dasharray": `${n} 100` })),
  el("b", {}, n === null ? "—" : String(n)));

export const lienExterne = url => el("a", { class: "externe", href: url, target: "_blank", rel: "noopener noreferrer" }, url.replace(/^https:\/\/|\/$/g, ""), icone("externe"));

// Barres horizontales : comparer des quantités, valeur écrite à côté.
export function barres(lignes) {
  const max = Math.max(1, ...lignes.map(l => l[1]));
  return el("ul", { class: "barres" }, lignes.map(([nom, n, ton]) => el("li", {}, el("span", {}, nom), el("b", {}, n.toLocaleString("fr-FR")),
    el("i", { class: ton || "" }, el("i", { style: { width: `${100 * n / max}%` } })))));
}

// Colonnes par jour, du plus ancien au plus récent ; un jour absent vaut zéro.
// On part du premier jour relevé : avant, il n'y avait pas de mesure, ce n'est pas zéro.
export function colonnes(parJour, maximum, unite) {
  const premier = parJour.reduce((a, x) => x.jour < a ? x.jour : a, "9999"), age = parJour.length ? Math.round((Date.now() - new Date(`${premier}T12:00`)) / 864e5) + 1 : 7;
  const jours = Math.max(7, Math.min(maximum, age));
  const valeurs = new Map(parJour.map(x => [x.jour, x.n]));
  const cases = Array.from({ length: jours }, (_, i) => {
    const d = new Date(); d.setHours(12, 0, 0, 0); d.setDate(d.getDate() - (jours - 1 - i));
    return [d, valeurs.get(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`) || 0];
  });
  const max = Math.max(1, ...cases.map(c => c[1])), jour = d => d.toLocaleDateString("fr-FR", { day: "numeric", month: "short" });
  return el("div", { class: "histo" },
    el("div", { class: "ligne doux" }, el("span", {}, `Total ${cases.reduce((a, c) => a + c[1], 0).toLocaleString("fr-FR")}`), el("span", {}, `Maximum ${parJour.length ? max.toLocaleString("fr-FR") : 0} par jour`)),
    el("div", { class: "colonnes", role: "img", "aria-label": `${unite} par jour sur ${jours} jours, total ${cases.reduce((a, c) => a + c[1], 0)}`, onpointerleave: () => { $("bulle").hidden = true; } },
      cases.map(([d, n]) => el("span", { onpointermove: ev => placerBulle(ev.clientX, ev.clientY, [`${jour(d)} : ${n.toLocaleString("fr-FR")} ${unite}`]) }, el("i", { style: { height: `${100 * n / max}%` } })))),
    el("div", { class: "ligne doux" }, el("span", {}, jour(cases[0][0])), el("span", {}, "aujourd'hui")));
}

const boutons = (sites, texte) => el("div", { class: "groupe" }, sites.map(p => el("button", { class: sites.length > 1 ? null : "principal", onclick: () => ouvrirFiche(p) }, sites.length > 1 ? [el("i", { class: "rond", style: { background: couleurSite(p) } }), p.nom] : texte)));
const guide = (ico, titre, texte, etapes, sites, action) => el("div", { class: "guide" }, el("span", { class: "guide-ico" }, icone(ico)),
  el("div", {}, el("h3", {}, titre), el("p", { class: "doux" }, texte), el("ol", { class: "etapes" }, etapes.map(t => el("li", {}, el("span", {}, t)))),
    sites.length > 1 && el("p", { class: "doux" }, `Reste à brancher (${sites.length}) :`), boutons(sites, action)));

export const copier = texte => el("button", { type: "button", onclick: async () => { try { await navigator.clipboard.writeText(texte); annoncer("Copié."); } catch { annoncer("Sélectionnez le texte pour le copier.", "info"); } } }, "Copier");
export const codeMesure = p => `<script defer src="${etat.donnees.adresse_publique || location.origin}/m.js" data-site="${p.id}"></script>`;

const CLE_CF = "https://dash.cloudflare.com/profile/api-tokens?permissionGroupKeys=" + encodeURIComponent('[{"key":"zone","type":"read"},{"key":"analytics","type":"read"}]') + "&accountId=*&zoneId=all&name=Monitor";
const vers = (url, texte) => el("a", { class: "externe", href: url, target: "_blank", rel: "noopener noreferrer" }, texte, icone("externe"));
export const etapes = (...l) => el("ol", { class: "etapes" }, l.filter(Boolean).map(t => el("li", {}, el("span", {}, t))));

function saisirCle(p) {
  const champ = el("input", { type: "password", required: "", maxlength: 300, autocomplete: "off", "aria-label": "Clé Cloudflare", placeholder: "Collez la clé ici" });
  const valider = el("button", { class: "principal" }, "Connecter"), erreur = el("p", { class: "erreur", role: "alert" });
  return el("form", { class: "champs cle-cf", onsubmit: async ev => {
    ev.preventDefault();
    valider.disabled = true; valider.textContent = "Vérification…"; erreur.textContent = "";
    try {
      const { sites } = await envoyer("POST", `/api/plateformes/${p.id}/cloudflare`, { cle: champ.value });
      champ.value = "";
      annoncer(`Cloudflare est connecté pour ${sites.join(", ")}.`);
      etat.recharger();
    } catch (e) { erreur.textContent = e.message; }
    valider.disabled = false; valider.textContent = "Connecter";
  } }, el("div", { class: "a-copier" }, champ, valider), erreur);
}

const parCode = p => el("details", {}, el("summary", {}, "Autre solution : ajouter une ligne au site"),
  etapes(["Copiez cette ligne :", el("div", { class: "a-copier" }, el("code", {}, codeMesure(p)), copier(codeMesure(p)))],
    "WordPress, Shopify, Wix et d'autres outils ont souvent une case « code personnalisé » dans leurs réglages : collez-la dedans. Sinon, donnez-la à la personne qui gère votre site.",
    "Ouvrez votre site : la première visite s'affiche ici dans la minute."),
  !etat.donnees.adresse_publique && el("p", { class: "correction" }, el("b", {}, "À savoir "), "Monitor tourne encore sur un ordinateur : vos visiteurs ne peuvent pas le joindre. Utilisez cette ligne une fois Monitor en ligne."),
  el("p", { class: "doux" }, "Pour un développeur : à placer dans le « head » de toutes les pages. Si le site a une politique CSP, autorisez l'adresse de Monitor dans script-src et connect-src."));

// Les étapes dépendent de l'endroit où le nom de domaine est géré : Monitor le détecte (`d`).
export function mesurerVisites(p, d) {
  const chez = d?.gere === "cloudflare", ailleurs = d?.gere === "ailleurs", vendeur = d?.nom || "votre vendeur de nom de domaine";
  const nuage = "Dans Cloudflare, ouvrez DNS puis Enregistrements, et passez au orange le nuage des lignes de votre site. Dans SSL/TLS, choisissez « Full (strict) ».";
  const cle = [vers(CLE_CF, "Créez la clé dans Cloudflare"), " : tout est déjà rempli, en lecture seule. Validez, puis copiez la clé affichée."];
  const intro = chez ? "Votre nom de domaine est déjà géré par Cloudflare : une clé suffit, sans toucher à votre site."
    : ailleurs ? `Votre nom de domaine est géré par ${d.nom || d.serveurs[0]}. Vous pouvez l'y laisser : il n'y a rien à racheter ni à transférer. Il suffit de faire passer les visites par Cloudflare, gratuit pour un petit site.`
      : d?.gere === "hebergeur" ? "Votre site utilise une adresse prêtée par son hébergeur : Cloudflare ne peut pas compter ses visites. Il faut votre propre nom de domaine, ou la solution ci-dessous."
        : "Avec un compte Cloudflare, gratuit pour un petit site, vos visiteurs s'affichent ici sans toucher à votre site.";
  return el("div", { class: "guide" }, el("span", { class: "guide-ico" }, icone("audience")), el("div", {}, el("h3", {}, "Voir vos visiteurs ", el("span", { class: "doux" }, "(facultatif)")),
    el("p", { class: "doux" }, intro),
    d?.vercel && !d.proxy && el("p", { class: "correction" }, el("b", {}, "Attention "), "Votre site est chez Vercel, qui déconseille de placer Cloudflare devant. Préférez l'autre solution, plus bas."),
    d?.gere !== "hebergeur" && [etapes(
      !chez && [vers("https://dash.cloudflare.com/sign-up", "Créez un compte Cloudflare"), ` et ajoutez-y ${d?.domaine || "votre nom de domaine"}. Comparez la liste qu'il a trouvée avec celle de ${vendeur}, surtout les lignes « MX » de vos e-mails.`],
      !chez && `Chez ${vendeur}, désactivez DNSSEC s'il est actif, puis remplacez les serveurs de noms (DNS) par les deux que Cloudflare vous donne. Cela peut prendre jusqu'à 24 heures.`,
      !d?.proxy && nuage, cle, ["Collez-la ici :", saisirCle(p)]),
    !chez && el("p", { class: "correction" }, el("b", {}, "Pas sûr de vous ? "), "Une erreur à ces étapes peut couper le site ou vos e-mails. Faites-les avec la personne qui gère votre nom de domaine.")],
    parCode(p),
    el("p", { class: "doux" }, "Sans ces chiffres, les pannes, la vitesse et la sécurité restent surveillées normalement.")));
}

export const etatCloudflare = p => el("div", { class: "ligne" },
  el("div", {}, el("strong", {}, p.source_cf?.erreur ? "Cloudflare : lecture impossible" : p.proxy_cf === false ? "Cloudflare ne voit pas encore ce site" : p.visites === "cloudflare" ? "Chiffres lus chez Cloudflare" : "Cloudflare est connecté"),
    el("p", { class: "doux" }, p.source_cf?.erreur || (p.proxy_cf === false ? `${p.visites ? "Vos visiteurs sont comptés par une autre source. " : ""}La clé marche, mais les visites n'y passent pas : ses chiffres sont ignorés. Pour l'activer, passez au orange le nuage de ce site dans Cloudflare (DNS, Enregistrements). Déconseillé si le site est chez Vercel.`
      : p.visites === "cloudflare" ? "Pour tout le nom de domaine, et une partie des robots est comptée : la réalité est plus basse. Mis à jour tous les quarts d'heure, en journées UTC."
      : p.visites ? "Il donne les pays et les menaces bloquées, pour tout le nom de domaine. Les visiteurs viennent d'une autre source, plus précise." : "Les premiers chiffres arrivent d'ici quelques heures."))),
  el("button", { onclick: async () => { try { await envoyer("DELETE", `/api/plateformes/${p.id}/cloudflare`); annoncer("Cloudflare est débranché de ce site."); etat.recharger(); } catch (e) { annoncer(e.message, "critique"); } } }, "Débrancher"));

const regions = new Intl.DisplayNames("fr", { type: "region" });
export const nomPays = c => { try { return /^[A-Z]{2}$/.test(c) && c !== "XX" ? regions.of(c) : "Inconnu"; } catch { return "Inconnu"; } };

export const brancherUtilisateurs = (...sites) => guide("audience", "Compter vos utilisateurs", "Comptes, inscriptions et connexions. Ils viennent d'un connecteur installé sur le site. Des nombres seulement, jamais de noms ni d'e-mails.",
  ["Déployez le site avec le connecteur (dossier connecteurs/django).", ["Ajoutez au backend du site une clé d'au moins 32 caractères, sous le nom ", el("code", {}, "MONITOR_CLE"), "."], "Saisissez l'adresse et la même clé dans les options du site."], sites, "Saisir l'adresse et la clé");

let minuterie = 0;
export function annoncer(texte, ton = "ok") {
  const z = $("annonce");
  z.className = ton; z.replaceChildren(pastille(ton), texte); z.hidden = false;
  clearTimeout(minuterie); minuterie = setTimeout(() => { z.hidden = true; }, 6000);
}

// Rond du compte : la photo, sinon les initiales.
export const avatar = ({ prenom, nom, email, photo }, classe = "") => photo
  ? el("img", { class: `avatar ${classe}`, src: `/api/compte/photo?v=${photo}`, alt: "" })
  : el("i", { class: `avatar ${classe}` }, (prenom && nom ? prenom[0] + nom[0] : email[0]).toUpperCase());
