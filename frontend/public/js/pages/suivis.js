// Onglet « Pages et tâches » : ce que la personne demande de suivre en plus de l'accueil.
import { envoyer } from "../api.js";
import { annoncer, badge, barreDispo, carte, copier, vide } from "../composants.js";
import { duree, el, ms, pastille, pct } from "../dom.js";
import { etat } from "../etat.js";
import { icone } from "../icones.js";

const FREQUENCES = { heure: "Toutes les heures", jour: "Tous les jours", semaine: "Toutes les semaines", mois: "Tous les mois" };
const ETATS = { attente: ["inconnu", "Attend son premier signal"], ok: ["ok", "Tout va bien"], echec: ["haute", "A échoué"], retard: ["haute", "En retard"] };
const ouverts = new Set();  // explications dépliées, à garder ouvertes quand la liste se met à jour

const champ = (libelle, attrs) => el("label", {}, libelle, el("input", attrs));

function retirer(nom, url) {
  const b = el("button", { type: "button", class: "icone", title: `Ne plus suivre ${nom}`, "aria-label": `Ne plus suivre ${nom}` }, icone("croix"));
  b.addEventListener("click", async () => {
    if (!b.classList.contains("danger")) { b.className = "danger"; b.replaceChildren("Retirer ?"); return; }
    b.disabled = true;
    try { await envoyer("DELETE", url); annoncer(`« ${nom} » n'est plus suivi.`); etat.recharger(); } catch (e) { annoncer(e.message, "critique"); b.disabled = false; }
  });
  return b;
}

// Formulaire court. `forcer` : proposer d'enregistrer quand même si la page ne répond pas.
function formulaire(champs, libelle, action, reussite) {
  const erreur = el("p", { class: "erreur", role: "alert" }), valider = el("button", { class: "principal" }, libelle);
  const quandMeme = el("button", { type: "button", hidden: "", onclick: () => envoi(true) }, "Ajouter quand même");
  async function envoi(forcer) {
    valider.disabled = quandMeme.disabled = true; erreur.textContent = ""; valider.textContent = "Vérification…";
    try {
      const r = await action(Object.fromEntries(new FormData(f)), forcer);
      f.reset(); quandMeme.hidden = true; annoncer(reussite(r)); etat.recharger();
    } catch (e) { erreur.textContent = e.message; quandMeme.hidden = e.statut !== 409; }
    valider.disabled = quandMeme.disabled = false; valider.textContent = libelle;
  }
  const f = el("form", { class: "champs en-ligne", onsubmit: ev => { ev.preventDefault(); envoi(false); } }, champs, el("div", { class: "groupe" }, valider, quandMeme), erreur);
  return f;
}

function lignePage(p, x) {
  const d = x.dernier, [ton, texte] = !d ? ["inconnu", "En attente"] : !d.ok ? ["critique", "Ne marche pas"] : d.detail ? ["moyenne", "Non vérifiée"] : ["ok", "Fonctionne"];
  return el("li", {}, el("div", { class: "suivi-nom" }, el("strong", {}, x.nom), el("a", { class: "doux", href: x.url, target: "_blank", rel: "noopener noreferrer" }, x.url.replace(/^https:\/\//, "")),
    d?.detail && el("span", { class: "doux" }, d.detail[0].toUpperCase() + d.detail.slice(1))),
  badge(ton, texte), el("b", { class: "suivi-vitesse" }, ms(d?.ok && !d.detail ? d.ms : null)),
  el("div", { class: "zone-dispo" }, barreDispo(x.barre, `${x.nom} sur 24 h`), el("b", {}, pct(x.h24.pct))),
  retirer(x.nom, `/api/plateformes/${p.id}/pages/${x.id}`));
}

function ligneTache(p, t) {
  const adresse = `${etat.donnees.adresse_publique || location.origin}/api/signal/${t.jeton}`, [ton, texte] = ETATS[t.etat];
  const commande = `&& curl -fsS -m 10 --retry 3 ${adresse}`;
  return el("li", { class: "tache" }, el("div", { class: "suivi-nom" }, el("strong", {}, t.nom),
    el("span", { class: "doux" }, `${FREQUENCES[t.frequence]} · ${t.dernier ? `dernier signal il y a ${duree(etat.donnees.maintenant - t.dernier)}` : "aucun signal reçu"}`)),
  badge(ton, texte), retirer(t.nom, `/api/plateformes/${p.id}/taches/${t.id}`),
  el("details", { open: ouverts.has(t.id) ? "" : null, ontoggle: ev => { ouverts[ev.target.open ? "add" : "delete"](t.id); } }, el("summary", {}, "Comment la brancher ?"),
    el("p", {}, "La tâche doit ouvrir cette adresse secrète chaque fois qu'elle a réussi. Donnez-la à la personne qui gère votre site :"),
    el("div", { class: "a-copier" }, el("code", {}, adresse), copier(adresse)),
    el("p", {}, "Pour un développeur, à ajouter à la fin de la commande :"),
    el("div", { class: "a-copier" }, el("code", {}, commande), copier(commande)),
    el("p", { class: "doux" }, "Pour signaler un échec tout de suite, ouvrez la même adresse suivie de /echec."),
    !etat.donnees.adresse_publique && el("p", { class: "correction" }, el("b", {}, "À savoir "), "Monitor tourne encore sur un ordinateur : vos sites ne peuvent pas le joindre. Branchez la tâche une fois Monitor en ligne, l'adresse aura changé.")));
}

function domaine(p) {
  if (p.domaine !== null && !p.echeance) return [el("div", { class: "calme" }, pastille(p.domaine <= 30 ? "moyenne" : "ok"), el("p", {}, `Date trouvée automatiquement : il reste ${p.domaine} jours avant le renouvellement.`))];
  if (!p.date_a_saisir && !p.echeance) return [el("p", { class: "doux" }, "Rien à faire : la date est en cours de recherche, ou cette adresse appartient à votre hébergeur.")];
  const date = el("input", { type: "date", name: "date", required: "", value: p.echeance || null });
  const enregistrer = v => envoyer("PUT", `/api/plateformes/${p.id}/echeance`, { date: v });
  return [el("p", { class: "doux" }, p.echeance ? `${p.domaine < 0 ? "La date est dépassée" : `Il reste ${p.domaine} jours`}. Après le renouvellement, mettez la nouvelle date ici.`
    : "Monitor n'a pas trouvé la date d'expiration de votre nom de domaine. Vous la verrez chez le vendeur qui vous l'a fourni, ou sur sa facture. Vous serez prévenu 30 jours avant."),
  formulaire([el("label", {}, "Date d'expiration", date)], "Enregistrer la date", v => enregistrer(v.date), r => `Date enregistrée pour ${r.sites.join(", ")}.`),
  p.echeance && el("button", { type: "button", onclick: async () => { try { await enregistrer(""); etat.recharger(); } catch (e) { annoncer(e.message, "critique"); } } }, "Retirer la date")];
}

export function monterSuivis(z, pid) {
  const pages = el("ul", { class: "suivis" }), taches = el("ul", { class: "suivis" }), nomDomaine = el("div", {});
  const base = `/api/plateformes/${pid}`;
  let vuDomaine = "";
  z.replaceChildren(el("div", { class: "grille" },
    carte("Pages importantes", [el("p", { class: "doux" }, "L'accueil peut s'afficher alors que la connexion ou le paiement ne marche plus. Ces pages sont vérifiées chaque minute."), pages,
      formulaire([champ("Nom", { name: "nom", required: "", maxlength: 60, placeholder: "Connexion" }), champ("Adresse de la page", { name: "adresse", required: "", maxlength: 300, placeholder: "/connexion" }),
        champ("Texte à y trouver (facultatif)", { name: "attendu", maxlength: 200, placeholder: "Se connecter" })], "Ajouter la page",
      (v, forcer) => envoyer("POST", `${base}/pages`, { ...v, forcer }), () => "La page est suivie.")], "large"),
    carte("Sauvegardes et tâches automatiques", [el("p", { class: "doux" }, "Chaque tâche prévient Monitor quand elle a fini. Si elle se tait, vous êtes alerté."), taches,
      formulaire([champ("Nom", { name: "nom", required: "", maxlength: 60, placeholder: "Sauvegarde de nuit" }),
        el("label", {}, "Elle doit tourner", el("select", { name: "frequence" }, Object.entries(FREQUENCES).map(([v, t]) => el("option", { value: v, selected: v === "jour" ? "" : null }, t))))], "Ajouter la tâche",
      v => envoyer("POST", `${base}/taches`, v), r => { ouverts.add(r.id); return "Tâche ajoutée. Il reste à la brancher."; })], "large"),
    carte("Date du nom de domaine", nomDomaine, "large")));
  return p => {
    // Une demande de confirmation en cours ne doit pas disparaître sous le doigt.
    if (!z.querySelector(".suivis .danger")) {
      pages.replaceChildren(...(p.pages.length ? p.pages.map(x => lignePage(p, x)) : [el("li", { class: "aucun" }, vide("inconnu", "Aucune page suivie", "Commencez par la connexion, l'inscription ou le paiement."))]));
      taches.replaceChildren(...(p.taches.length ? p.taches.map(t => ligneTache(p, t)) : [el("li", { class: "aucun" }, vide("inconnu", "Aucune tâche suivie", "La sauvegarde de votre site est la première à suivre."))]));
    }
    const cle = JSON.stringify([p.domaine, p.echeance, p.date_a_saisir]);
    if (cle !== vuDomaine) { vuDomaine = cle; nomDomaine.replaceChildren(...domaine(p).filter(Boolean)); }
  };
}
