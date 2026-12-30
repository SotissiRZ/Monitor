// Onglet « Analyse » : fouiller ce que le serveur a reçu, ce qu'il a écrit et ce qui a été mis en ligne.
import { api } from "../api.js";
import { badge, carte, copier, indicateur, segments, vide } from "../composants.js";
import { duree, el, heure, ms, pluriel, tableau } from "../dom.js";
import { ouvrirFiche } from "../fiche.js";
import { placerBulle } from "../graphique.js";
import { icone } from "../icones.js";

const VUES = { demandes: "Demandes", messages: "Messages du serveur", reseau: "Réseau", versions: "Mises en ligne" };
const PERIODES = [[1, "1 h"], [24, "24 h"], [168, "7 j"]];
const NIVEAUX = { erreur: ["critique", "Erreur"], attention: ["moyenne", "À surveiller"], info: ["inconnu", "Information"] };
const LISTES = { pages: "Par page", erreurs: "Pannes", refus: "Refusées", lentes: "Plus lentes", dernieres: "Dernières" };
const TRIS = { n: "Plus demandées", p95: "Plus lentes", erreur: "Plus de pannes", refus: "Plus de refus" };
// Gardés quand on change d'onglet ou de site.
const vue = { nom: "demandes", heures: 24, service: "", niveau: "", texte: "", liste: "pages", tri: "n", direct: false };

const nombre = n => n.toLocaleString("fr-FR");
const part = (n, total) => total ? `${(100 * n / total).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} %` : "—";
const choix = (libelle, valeurs, actuel, changer) => segments(libelle, ...valeurs.map(([v, nom]) =>
  el("button", { type: "button", "aria-pressed": String(v === actuel), onclick: () => changer(v) }, nom)));
const liste = (libelle, valeurs, actuel, changer) => el("select", { "aria-label": libelle, onchange: ev => changer(ev.target.value) },
  valeurs.map(([v, nom]) => el("option", { value: v, selected: v === actuel ? "" : false }, nom)));

// Colonnes empilées dans le temps.
function histogramme(tranches, series, detail, ecrire = nombre) {
  const total = t => series.reduce((a, [c]) => a + t[c], 0), max = Math.max(ecrire === nombre ? 1 : .001, ...tranches.map(total)), n = tranches.length, long = tranches[n - 1].ts - tranches[0].ts > 86400;
  return el("div", { class: "histo" },
    el("div", { class: "ligne doux" }, el("span", { class: "cles" }, series.map(([, nom, ton]) => el("span", {}, el("i", { class: `rond ${ton}` }), nom))), el("span", {}, `Maximum ${ecrire(max)}`)),
    el("div", { class: "colonnes empilees", role: "img", "aria-label": `Évolution dans le temps : ${series.map(([c, nom]) => `${nom} ${ecrire(tranches.reduce((a, t) => a + t[c], 0))}`).join(", ")}`, onpointerleave: () => { document.getElementById("bulle").hidden = true; } },
      tranches.map(t => el("span", { onpointermove: ev => placerBulle(ev.clientX, ev.clientY, [el("b", {}, heure(t.ts, true)), ...series.map(([c, nom]) => el("div", {}, `${nom} : ${ecrire(t[c])}`)), ...(detail ? detail(t) : [])]) },
        series.map(([c, , ton]) => t[c] > 0 && el("i", { class: ton, style: { height: `${100 * t[c] / max}%` } }))))),
    el("div", { class: "ligne doux" }, el("span", {}, heure(tranches[0].ts, long)), el("span", {}, heure(tranches[Math.floor(n / 2)].ts, long)), el("span", {}, "maintenant")));
}

// Attente des visiteurs : moitié, 95 % et 99 % des demandes. Une tranche sans demande laisse un trou.
function attentes(tranches) {
  const L = 1000, H = 160, series = [["p99", "99 % sous", "--s3"], ["p95", "95 % sous", "--s2"], ["p50", "La moitié sous", "--s1"]];
  const max = Math.max(100, ...tranches.map(t => t.p99 || 0)), x = i => i / Math.max(1, tranches.length - 1) * L, y = v => H - v / max * (H - 6);
  const svg = el("svg", { viewBox: `0 0 ${L} ${H}`, preserveAspectRatio: "none", class: "attentes", role: "img", "aria-label": `Temps d'attente, maximum ${ms(max)}` });
  for (const f of [0, .5, 1]) svg.append(el("line", { x1: 0, x2: L, y1: y(max * f), y2: y(max * f), stroke: "var(--trait)", "vector-effect": "non-scaling-stroke" }));
  for (const [c, , couleur] of series) {
    let d = "", seul = true;
    tranches.forEach((t, i) => {
      if (t[c] === null) { seul = true; return; }
      const isole = seul && (tranches[i + 1]?.[c] ?? null) === null;
      d += `${seul ? "M" : "L"}${x(i).toFixed(1)} ${y(t[c]).toFixed(1)}${isole ? "h.01" : ""}`; seul = false;
    });
    svg.append(el("path", { d, fill: "none", stroke: `var(${couleur})`, "stroke-width": 2, "vector-effect": "non-scaling-stroke", "stroke-linejoin": "round", "stroke-linecap": "round" }));
  }
  const repere = el("line", { y1: 0, y2: H, stroke: "var(--axe)", "vector-effect": "non-scaling-stroke", visibility: "hidden" });
  svg.append(repere);
  svg.addEventListener("pointermove", ev => {
    const r = svg.getBoundingClientRect(), i = Math.max(0, Math.min(tranches.length - 1, Math.round((ev.clientX - r.left) / r.width * (tranches.length - 1)))), t = tranches[i];
    repere.setAttribute("x1", x(i)); repere.setAttribute("x2", x(i)); repere.setAttribute("visibility", "visible");
    placerBulle(ev.clientX, ev.clientY, [el("b", {}, heure(t.ts, true)), ...(t.n ? [...series].reverse().map(([c, nom]) => el("div", {}, `${nom} : ${ms(t[c])}`)) : [el("div", {}, "Aucune demande")])]);
  });
  svg.addEventListener("pointerleave", () => { document.getElementById("bulle").hidden = true; repere.setAttribute("visibility", "hidden"); });
  const long = tranches.at(-1).ts - tranches[0].ts > 86400;
  return el("div", { class: "histo" },
    el("div", { class: "ligne doux" }, el("span", { class: "cles" }, [...series].reverse().map(([, nom, couleur]) => el("span", {}, el("i", { class: "rond", style: { background: `var(${couleur})` } }), nom))), el("span", {}, `Haut du graphique : ${ms(max)}`)),
    svg, el("div", { class: "ligne doux" }, el("span", {}, heure(tranches[0].ts, long)), el("span", {}, "maintenant")));
}

function tableDemandes(d, redessiner) {
  const garde = x => (!vue.service || x.service === vue.service) && (!vue.texte || x.page.toLowerCase().includes(vue.texte.toLowerCase()));
  if (vue.liste === "pages") {
    const pages = d.pages.filter(garde).sort((a, b) => b[vue.tri] - a[vue.tri]).slice(0, 50);
    return [el("div", { class: "ligne" }, el("span", { class: "doux" }, "Une ligne par page. « … » remplace un numéro qui change."), liste("Trier", Object.entries(TRIS), vue.tri, v => { vue.tri = v; redessiner(); })),
      pages.length ? el("div", { class: "defile" }, tableau(["Page", "Service", "Demandes", "La moitié sous", "95 % sous", "Refus", "Pannes"],
        pages.map(x => [`${x.methode} ${x.page}`, x.service, nombre(x.n), ms(x.p50), ms(x.p95), x.refus ? part(x.refus, x.n) : "—", x.erreur ? part(x.erreur, x.n) : "—"]), 2)) : vide("inconnu", "Aucune page ne correspond")];
  }
  const lignes = d[vue.liste].filter(garde);
  return lignes.length ? el("div", { class: "defile" }, tableau(["Quand", "Page", "Service", "Réponse", "Attente"], lignes.map(x => [heure(x.ts, true), `${x.methode} ${x.page}`, x.service, x.code, ms(x.ms)]), 3))
    : vide(["erreurs", "refus"].includes(vue.liste) ? "ok" : "inconnu", { erreurs: "Aucune panne sur la période", refus: "Aucune demande refusée" }[vue.liste] || "Rien à afficher");
}

function demandes(d) {
  const b = d.bilan;
  if (!b.n) return [carte(null, vide("inconnu", "Aucune demande sur la période", "Élargissez la période, ou attendez les prochains visiteurs."))];
  const hote = el("div", { class: "pile" }), outils = el("div", { class: "groupe" });
  function redessiner() {
    outils.replaceChildren(choix("Liste", Object.entries(LISTES), vue.liste, v => { vue.liste = v; redessiner(); }));
    hote.replaceChildren(...[tableDemandes(d, redessiner)].flat());
  }
  redessiner();
  const recherche = el("input", { type: "search", placeholder: "Chercher une page", "aria-label": "Chercher une page", value: vue.texte, oninput: ev => { vue.texte = ev.target.value; redessiner(); } });
  return [
    el("div", { class: "indicateurs" }, indicateur("Demandes", nombre(b.n), "reçues"), indicateur("Attente courante", ms(b.p50), "la moitié attend moins"),
      indicateur("Attente des plus lentes", ms(b.p95), "95 % attendent moins"), indicateur("Refusées", part(b.refus, b.n), `${nombre(b.refus)}, page introuvable ou accès refusé`),
      indicateur("Pannes", part(b.erreur, b.n), `${nombre(b.erreur)}, le serveur a échoué`, b.erreur ? "critique" : "")),
    el("div", { class: "grille" },
      carte("Demandes reçues", histogramme(d.tranches, [["ok", "Réussies", "s1"], ["refus", "Refusées", "moyenne"], ["erreur", "Pannes", "critique"]])),
      carte("Temps d'attente", attentes(d.tranches)),
      carte("Détail", [el("div", { class: "ligne filtres" }, outils, el("div", { class: "groupe" }, recherche, liste("Service", [["", "Tous les services"], ...d.services.map(s => [s, s])], vue.service, v => { vue.service = v; redessiner(); }))), hote], "large")),
    el("p", { class: "doux" }, `${d.robots ? `${pluriel(d.robots, "demande de robot qui cherche des failles, mise", "demandes de robots qui cherchent des failles, mises")} à part : voir l'onglet Sécurité. ` : ""}Les contrôles de Monitor ne sont pas comptés.`)];
}

const TONS = { erreur: ["critique", "À traiter"], attention: ["moyenne", "À surveiller"], info: ["ok", "Sans gravité"] };
const technique = (texte, ouvert) => el("details", { class: "technique", open: ouvert ? "" : false }, el("summary", {}, "Pour le développeur"), el("pre", {}, texte), copier(texte));

// Les messages identiques qui se suivent tiennent sur une ligne.
function regrouper(lignes) {
  const blocs = [];
  for (const x of lignes) {
    const b = blocs.at(-1), cle = [x.service, x.niveau, x.clair?.titre || x.texte].join();
    if (b?.cle === cle) { b.n++; if (b.n <= 5) b.texte += `\n\n${x.texte}`; } else blocs.push({ ...x, cle, n: 1 });
  }
  return blocs;
}

function ligneMessage(x) {
  const [ton, nom] = NIVEAUX[x.niveau];
  const tete = [el("time", { class: "doux" }, heure(x.ts, true)), el("i", { class: `rond ${ton}`, title: nom }), el("span", { class: "doux service" }, x.service),
    el("span", { class: "dit" }, x.clair?.titre || x.texte.split("\n")[0], x.n > 1 && el("span", { class: "doux" }, ` ${nombre(x.n)} fois de suite`))];
  if (!x.clair && !x.texte.includes("\n")) return el("div", { class: "trace" }, tete);
  return el("details", { class: "trace" }, el("summary", {}, tete), el("div", { class: "explique" },
    x.clair && el("p", {}, x.clair.sens), x.clair && el("p", {}, el("strong", {}, "Que faire ? "), x.clair.faire), technique(x.texte, !x.clair)));
}

function messages(d, chercher) {
  const lignes = el("div", { class: "traces" }, regrouper(d.lignes).map(ligneMessage)), graves = d.groupes.filter(g => g.niveau !== "info").length;
  const plus = el("button", { onclick: async () => {
    plus.disabled = true;
    try { const s = await d.avant(d.lignes.at(-1).ts); d.lignes = s.lignes; lignes.append(...regrouper(s.lignes).map(ligneMessage)); plus.hidden = !s.suite; } catch (e) { plus.replaceChildren(e.message); }
    plus.disabled = false;
  } }, "Voir plus ancien");
  plus.hidden = !d.suite;
  return [el("div", { class: "grille" },
    d.lignes.length > 0 && carte(graves ? pluriel(graves, "problème à regarder", "problèmes à regarder") : "Aucun problème à traiter", d.groupes.length ? el("ul", { class: "groupes" }, d.groupes.map(g => el("li", {}, badge(...TONS[g.niveau]),
      el("div", {}, el("strong", {}, g.clair.titre), el("span", {}, g.clair.sens), el("span", {}, el("b", {}, "Que faire ? "), g.clair.faire),
        el("span", { class: "doux" }, `${pluriel(g.n, "fois", "fois")} dans ${g.service}, la dernière il y a ${duree(Date.now() / 1000 - g.dernier)}`), technique(g.texte)),
      el("button", { onclick: () => chercher(g) }, "Voir")))) : vide("ok", "Votre serveur n'a rien signalé d'anormal"), "large"),
    carte("Messages dans le temps", d.lignes.length ? histogramme(d.tranches, [["info", "Vie normale", "s1"], ["attention", "À surveiller", "moyenne"], ["erreur", "Erreurs", "critique"]]) : vide("inconnu", "Aucun message ne correspond", "Élargissez la période ou changez la recherche."), "large"),
    d.lignes.length > 0 && carte("Journal du serveur", [el("p", { class: "doux" }, "Touchez une ligne pour l'explication. Le texte d'origine reste disponible pour votre développeur."), lignes, plus], "large")),
  el("p", { class: "doux" }, "Mots de passe et clés sont masqués. Monitor lit ces messages chez votre hébergeur et n'en garde aucune copie.")];
}

const mo = v => v >= 1000 ? `${(v / 1000).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} Go` : v >= 1 ? `${v.toLocaleString("fr-FR", { maximumFractionDigits: 1 })} Mo` : v > 0 ? `${Math.max(1, Math.round(v * 1000))} Ko` : "0";

function reseau(d) {
  const somme = c => d.services.reduce((a, s) => a + s[c], 0), ouvertes = d.services.flatMap(s => s.portes), bases = ouvertes.filter(p => p.base);
  return [
    el("div", { class: "indicateurs" }, indicateur("Données reçues", mo(somme("recu")), "ce qui arrive sur le site"), indicateur("Données envoyées", mo(somme("envoye")), "ce qui sort du site"),
      indicateur("Contacts extérieurs", nombre(d.nb_contacts), "adresses appelées en 1 h"),
      indicateur("Comportement", d.suspects.length ? "Suspect" : "Normal", "sur la dernière heure", d.suspects.length ? "critique" : "ok")),
    el("div", { class: "grille" },
      d.suspects.length > 0 && carte("À vérifier maintenant", [el("ul", {}, d.suspects.map(s => el("li", {}, s.detail))), el("p", {}, "Un pirate se sert peut-être de votre serveur. Montrez ceci à votre développeur aujourd'hui."), el("a", { class: "bouton principal", href: "#/guides/minage" }, "Que faire ?")], "large"),
      carte("Données échangées", somme("recu") + somme("envoye") ? histogramme(d.tranches, [["recu", "Reçues", "s1"], ["envoye", "Envoyées", "s2"]], null, mo) : vide("inconnu", "Pas encore de mesure", "Les premiers chiffres arrivent dans quelques minutes."), "large"),
      carte("Ce qui est ouvert sur Internet", [el("div", { class: "defile" }, tableau(["Service", "Accès", "Reçues", "Envoyées"], d.services.map(s => [s.nom,
        s.portes.some(p => p.base) ? badge("moyenne", "Base ouverte à tous") : s.public ? badge("ok", "Public") : s.portes.length ? badge("inconnu", "Accès direct") : badge("ok", "Privé"), mo(s.recu), mo(s.envoye)]), 2)),
        el("p", { class: "doux" }, bases.length ? "Votre base de données peut être appelée depuis n'importe où. Fermez cet accès s'il ne sert pas." : "Vos bases de données ne sont pas joignables depuis Internet.")], "large"),
      carte("Qui votre serveur appelle (dernière heure)", d.contacts.length ? [el("div", { class: "defile" }, tableau(["Adresse", "Pour quoi", "Service", "Volume"], d.contacts.slice(0, 20).map(c => [c.nom || c.adresse,
        c.suspect ? badge("critique", c.usage) : c.usage, c.service, mo(c.octets / 1e6)]), 3)), d.contacts.every(c => c.usage === "Test de connexion") && el("p", { class: "doux" }, "Ces petits signaux vérifient que la connexion à Internet marche. Ils viennent sans doute de l'hébergeur et sont sans danger.")] : vide("ok", "Aucun appel vers l'extérieur"), "large")),
    el("p", { class: "doux" }, `${d.partiel ? "Beaucoup d'activité : seule la fin de la dernière heure est examinée. " : ""}Monitor compare ce trafic aux 7 derniers jours et vous alerte s'il devient anormal. Il ne bloque rien lui-même. Les échanges entre vos propres services ne sont pas comptés.`)];
}

function versions(d) {
  if (!d.versions.length) return [carte(null, vide("inconnu", "Aucune mise en ligne trouvée"))];
  const effet = v => {
    const [av, ap] = v.effet.p95, [ea, ep] = v.effet.pct_5xx;
    if (av === null || ap === null) return el("span", { class: "doux" }, "Effet non mesuré");
    const ecart = ap - av, change = Math.abs(ecart) > 100 && Math.abs(ecart) > av * .3;
    return el("div", { class: "effet" }, badge(ep > ea + 1 ? "critique" : change && ecart > 0 ? "moyenne" : "ok", ep > ea + 1 ? "Plus de pannes" : change ? (ecart > 0 ? "Plus lent" : "Plus rapide") : "Pas de changement"),
      el("span", { class: "doux" }, `Attente : ${ms(av)} avant, ${ms(ap)} après`));
  };
  return [carte("Dernières mises en ligne", [el("ul", { class: "versions" }, d.versions.map(v => el("li", {}, el("time", { class: "doux" }, heure(v.ts, true)),
    el("div", {}, el("strong", {}, v.titre || "Mise en ligne sans description"), el("span", { class: "doux" }, [v.commit, v.branche && `branche ${v.branche}`].filter(Boolean).join(", ")),
      el("div", { class: "groupe" }, v.services.map(s => el("span", { class: `badge ${s.ton}` }, el("i", {}), `${s.nom} : ${s.statut.toLowerCase()}`)))), effet(v)))),
  el("p", { class: "doux" }, "L'effet compare l'attente de 95 % des visiteurs une heure avant et une heure après. Le trafic change aussi au fil de la journée : c'est un indice, pas une preuve.")])];
}

export function monterAnalyse(corps, pid, trouver) {
  const barre = el("div", { class: "barre" }), zone = el("div", { class: "pile analyse" }), note = el("span", { class: "doux", role: "status" });
  let demande = 0;

  if (!trouver()?.railway) {
    corps.replaceChildren(carte(null, el("div", { class: "guide" }, el("span", { class: "guide-ico" }, icone("pouls")), el("div", {},
      el("h3", {}, "Voir ce qui se passe dans votre serveur"),
      el("p", { class: "doux" }, "Pages les plus lentes, erreurs expliquées, trafic réseau et effet de chaque mise en ligne. Monitor sait lire ces informations pour les sites hébergés chez Railway."),
      el("p", { class: "doux" }, "Votre site est hébergé ailleurs ? Les pannes, la vitesse, les pages importantes et la sécurité restent surveillées de la même façon."),
      el("button", { class: "principal", onclick: () => ouvrirFiche(trouver()) }, "Ajouter la clé Railway")))));
    return () => {};
  }

  const recharger = () => { dessinerBarre(); charger(); };
  function dessinerBarre(services = null) {
    if (services) vue.connus = services;
    const m = vue.nom === "messages";
    barre.replaceChildren(choix("Vue", Object.entries(VUES), vue.nom, v => { Object.assign(vue, { nom: v, texte: "", service: "", connus: null }); zone.replaceChildren(); recharger(); }), ...(vue.nom === "versions" ? [] : [
      choix("Période", PERIODES, vue.heures, v => { vue.heures = v; recharger(); })]), ...(m ? [
      choix("Niveau", [["", "Tous"], ["erreur", "Erreurs"], ["attention", "À surveiller"], ["info", "Infos"]], vue.niveau, v => { vue.niveau = v; recharger(); }),
      liste("Service", [["", "Tous les services"], ...(vue.connus || []).map(s => [s, s])], vue.service, v => { vue.service = v; recharger(); }),
      el("input", { type: "search", placeholder: "Chercher un mot, puis Entrée", "aria-label": "Chercher dans les messages", maxlength: 120, value: vue.texte, onchange: ev => { vue.texte = ev.target.value.trim(); recharger(); } }),
      el("button", { type: "button", "aria-pressed": String(vue.direct), title: "Actualiser toutes les 10 secondes", onclick: () => { vue.direct = !vue.direct; recharger(); } }, "En direct")] : []), note);
  }

  async function charger(silencieux) {
    const n = ++demande, m = vue.nom === "messages";
    const lire = avant => api(`/api/plateformes/${pid}/${vue.nom}?${new URLSearchParams(vue.nom === "versions" ? {} : { heures: vue.heures, ...(m ? { niveau: vue.niveau, service: vue.service, texte: vue.texte } : {}), ...(avant ? { avant } : {}) })}`);
    if (!silencieux) { note.textContent = "Lecture chez votre hébergeur…"; zone.classList.add("attend"); }
    try {
      const d = await lire();
      if (n !== demande || !corps.isConnected) return;
      const defilement = scrollY;
      if (m) { d.avant = lire; if (vue.connus?.join() !== d.services.join() && !barre.contains(document.activeElement)) dessinerBarre(d.services); }
      zone.replaceChildren(...{ demandes, messages: x => messages(x, g => { Object.assign(vue, { niveau: g.niveau, service: g.service, texte: "" }); recharger(); }), reseau, versions }[vue.nom](d).filter(Boolean));
      note.textContent = d.partiel ? `Beaucoup d'activité : affiché depuis le ${heure(d.debut, true)}.` : `Lu à ${heure(Date.now() / 1000)}.`;
      if (silencieux) scrollTo({ top: defilement, behavior: "instant" });
    } catch (e) {
      if (n === demande && corps.isConnected) { note.textContent = ""; if (!silencieux) zone.replaceChildren(carte(null, vide("haute", "Lecture impossible", e.message))); }
    }
    if (n === demande) zone.classList.remove("attend");
  }

  corps.replaceChildren(barre, zone);
  recharger();
  // Ne rien remplacer pendant une lecture : détail ouvert, texte sélectionné ou saisie en cours.
  const occupe = () => zone.querySelector("details[open]") || corps.contains(document.activeElement) && document.activeElement.matches("input,select") || String(getSelection()) || document.hidden;
  const minuterie = setInterval(() => {
    if (!corps.isConnected) { clearInterval(minuterie); return; }
    if (vue.nom === "messages" && vue.direct && !occupe()) charger(true);
  }, 10000);
  return premiere => { if (!premiere && vue.nom === "demandes" && !occupe()) charger(true); };
}
