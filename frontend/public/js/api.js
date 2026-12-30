import { $ } from "./dom.js";

export async function api(url, options) {
  const r = await fetch(url, options);
  if (r.status === 401) { $("app").hidden = true; $("connexion").hidden = false; $("mdp").focus(); throw new Error("Session expirée"); }
  if (!r.ok) {
    const { detail } = await r.json().catch(() => ({}));
    throw Object.assign(new Error(typeof detail === "string" ? detail : `Erreur ${r.status}`), { statut: r.status });
  }
  return r.json();
}

export const envoyer = (methode, url, corps) =>
  api(url, { method: methode, headers: { "Content-Type": "application/json" }, body: corps && JSON.stringify(corps) });
