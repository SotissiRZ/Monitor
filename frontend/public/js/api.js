export async function api(url, options) {
  const r = await fetch(url, options);
  if (r.status === 401) { dispatchEvent(new Event("deconnecte")); throw Object.assign(new Error("Reconnectez-vous."), { statut: 401 }); }
  if (!r.ok) {
    const { detail } = await r.json().catch(() => ({}));
    throw Object.assign(new Error(typeof detail === "string" ? detail : r.status === 422 ? "Une information saisie n'est pas correcte." : "Le service ne répond pas. Réessayez dans un instant."), { statut: r.status });
  }
  return r.json();
}

export const envoyer = (methode, url, corps) =>
  api(url, { method: methode, headers: { "Content-Type": "application/json" }, body: corps && JSON.stringify(corps) });
