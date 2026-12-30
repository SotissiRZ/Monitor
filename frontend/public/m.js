// Mesure des visites pour les sites surveillés par Monitor. Ni cookie, ni donnée personnelle.
(() => {
  const moi = document.currentScript || document.querySelector('script[data-site][src$="/m.js"]'), site = moi?.dataset.site;
  if (!site || navigator.webdriver || !navigator.sendBeacon) return;
  const vers = new URL("/api/visite", moi.src).href;
  let vue = null, venu = null;
  try { const h = document.referrer ? new URL(document.referrer).hostname : ""; venu = h === location.hostname ? null : h; } catch { /* provenance illisible */ }
  const noter = () => {
    if (location.pathname === vue) return;
    vue = location.pathname;
    navigator.sendBeacon(vers, JSON.stringify({ s: site, p: vue, r: venu }));
    venu = null;
  };
  // Sites qui changent de page sans recharger (React, Next.js, Vue…).
  const pousser = history.pushState;
  history.pushState = function (...a) { pousser.apply(this, a); noter(); };
  addEventListener("popstate", noter);
  noter();
})();
