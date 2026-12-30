// Ce que voit une personne non connectée : présentation, connexion, inscription et choix du mot de passe.
import { api, envoyer } from "../api.js";
import { motDePasse } from "../composants.js";
import { $, el, pastille } from "../dom.js";
import { icone } from "../icones.js";

const POINTS = [
  ["horloge", "Vérifié chaque minute", "Jour et nuit, comme si un visiteur ouvrait votre site."],
  ["courrier", "Prévenu par e-mail", "Panne, lenteur, nom de domaine à renouveler : vous savez quoi faire."],
  ["securite", "Protection contrôlée", "Une note sur 100 et la liste de ce qu'il faut corriger."],
];
const champ = (id, nom, type, aide, attrs = {}) => [el("label", { for: id }, nom), type === "password" ? motDePasse({ id, "aria-describedby": aide ? `${id}-aide` : null, ...attrs }) : el("input", { id, type, required: "", ...attrs }), aide && el("p", { id: `${id}-aide`, class: "doux" }, aide)];
const email = () => champ("a-email", "Adresse e-mail", "email", "", { autocomplete: "email", maxlength: 200, placeholder: "vous@exemple.com" });
const identite = () => el("div", { class: "deux" }, el("div", {}, champ("a-prenom", "Prénom", "text", "", { autocomplete: "given-name", maxlength: 60 })), el("div", {}, champ("a-nom", "Nom", "text", "", { autocomplete: "family-name", maxlength: 60 })));
const nouveau = () => [champ("a-mdp", "Mot de passe", "password", "10 caractères au moins. Plusieurs mots à la suite, c'est parfait.", { autocomplete: "new-password", minlength: 10 }),
  champ("a-mdp2", "Confirmez le mot de passe", "password", "", { autocomplete: "new-password" })];

export const jetonLien = () => location.hash.match(/^#\/lien\/([\w-]+)$/)?.[1];

export async function afficherAccueil(entrer, mode = jetonLien() ? "lien" : "connexion") {
  const zone = $("accueil");
  $("app").hidden = true; zone.hidden = false;
  document.title = "Monitor";
  const { inscription } = await api("/api/acces").catch(() => ({ inscription: "fermee" }));
  const aller = m => () => afficherAccueil(entrer, m);
  const lien = (texte, m) => el("button", { type: "button", class: "lien", onclick: aller(m) }, texte);
  const lire = id => $(id).value;
  const choisi = () => { if (lire("a-mdp") !== lire("a-mdp2")) { $("a-mdp2").focus(); throw new Error("Les deux mots de passe sont différents."); } return lire("a-mdp"); };
  const qui = () => ({ prenom: lire("a-prenom"), nom: lire("a-nom") });
  let recu = null, perime = "";
  if (mode === "lien") try { recu = await envoyer("POST", "/api/comptes/lien/verifier", { jeton: jetonLien() }); } catch (e) { perime = e.message; }
  const parMail = async () => { await envoyer("POST", "/api/comptes/lien", { email: lire("a-email") }); confirmer(lire("a-email")); };

  const ecrans = {
    connexion: { titre: "Bon retour", bouton: "Se connecter", contenu: () => [email(), champ("a-mdp", "Mot de passe", "password", "", { autocomplete: "current-password" }), el("div", { class: "oubli" }, lien("Mot de passe oublié ?", "oubli"))],
      action: async () => { await envoyer("POST", "/api/connexion", { email: lire("a-email"), mot_de_passe: lire("a-mdp") }); entrer(); },
      bas: [el("p", {}, "Pas encore de compte ? ", lien("Créer un compte", "inscription"))] },
    inscription: { titre: "Créez votre compte gratuit", bouton: inscription === "email" ? "Recevoir mon lien d'inscription" : "Créer mon compte", ferme: inscription === "fermee" && "Les inscriptions ne sont pas encore ouvertes. Revenez bientôt.",
      contenu: () => [inscription === "directe" && identite(), email(), inscription === "directe" ? nouveau() : el("p", { class: "doux" }, "Vous indiquerez votre nom et votre mot de passe en ouvrant le lien reçu par e-mail."),
        el("p", { class: "doux" }, "Votre adresse sert seulement à vous connecter et à vous prévenir. Vous pouvez supprimer votre compte à tout moment.")],
      action: async () => { if (inscription === "email") return parMail(); await envoyer("POST", "/api/comptes", { ...qui(), email: lire("a-email"), mot_de_passe: choisi() }); history.replaceState(null, "", "#/"); entrer(); },
      bas: [el("p", {}, "Déjà un compte ? ", lien("Se connecter", "connexion"))] },
    oubli: { titre: "Mot de passe oublié", bouton: "Recevoir un lien", ferme: inscription !== "email" && "L'envoi d'e-mails n'est pas encore activé sur ce service : impossible de vous envoyer un lien pour l'instant.",
      contenu: () => [el("p", { class: "doux" }, "Donnez l'adresse de votre compte : nous vous envoyons un lien pour choisir un nouveau mot de passe."), email()], action: parMail, bas: [lien("Retour à la connexion", "connexion")] },
    lien: { titre: recu?.nouveau ? "Terminez votre inscription" : "Choisissez un nouveau mot de passe", bouton: recu?.nouveau ? "Créer mon compte" : "Enregistrer et entrer", ferme: perime,
      contenu: () => [el("p", { class: "doux" }, "Compte : ", el("b", {}, recu.email)), recu.nouveau && identite(), nouveau()],
      action: async () => { await envoyer("POST", "/api/comptes/mot-de-passe", { ...(recu.nouveau ? qui() : {}), jeton: jetonLien(), mot_de_passe: choisi() }); history.replaceState(null, "", "#/"); entrer(); },
      bas: [lien("Demander un nouveau lien", "oubli")] },
  };
  const e = ecrans[mode], erreur = el("p", { class: "erreur", role: "alert" }), valider = el("button", { class: "principal" }, e.bouton);
  const carte = el("form", { class: "carte", onsubmit: async ev => {
    ev.preventDefault();
    valider.disabled = true; erreur.textContent = "";
    try { await e.action(); } catch (x) { erreur.textContent = x.message; }
    valider.disabled = false;
  } }, (mode === "connexion" || mode === "inscription") && el("div", { class: "segments" }, [["connexion", "Se connecter"], ["inscription", "Créer un compte"]].map(([m, nom]) => el("button", { type: "button", "aria-pressed": mode === m, onclick: aller(m) }, nom))),
    el("h2", {}, e.titre), e.ferme ? el("p", { class: "avis" }, e.ferme) : [e.contenu(), valider], erreur, el("div", { class: "bas" }, e.bas));
  function confirmer(adresse) {
    carte.replaceChildren(pastille("ok"), el("h2", {}, "Regardez vos e-mails"), el("p", {}, "Si tout est correct, un lien arrive dans quelques instants à ", el("b", {}, adresse), "."),
      el("p", { class: "doux" }, "Rien reçu ? Regardez dans les courriers indésirables."), el("div", { class: "bas" }, lien("Retour à la connexion", "connexion")));
  }
  zone.replaceChildren(
    el("section", { class: "promesse" }, el("div", { class: "marque" }, el("img", { src: "/icone.svg", alt: "", width: 34, height: 34 }), el("strong", {}, "Monitor")),
      el("h1", {}, "Votre site est en panne ? Soyez le premier à le savoir."),
      el("ul", {}, POINTS.map(([ico, titre, texte]) => el("li", {}, el("span", { class: "ico-carre" }, icone(ico)), el("div", {}, el("strong", {}, titre), el("span", { class: "doux" }, texte)))))),
    carte);
  carte.querySelector("input")?.focus({ preventScroll: true });
}
