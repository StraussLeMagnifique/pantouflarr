"use strict";
// Apparence choisie sur cet appareil. Chargé avant la page : elle s'affiche tout de suite avec le bon thème.
// nom, couleur du haut de l'écran en sombre puis en clair (les autres couleurs sont dans themes.css)
const THEMES = {
  actuel: [T("Actuel"), "#111214", "#f4f4f2"],
  verre: [T("Verre teinté"), "#2a2017", "#d9c8ae"],
  salle: [T("Salle obscure"), "#000000", "#ffffff"],
  natif: [T("Natif iPhone"), "#000000", "#f2f2f7"],
  velours: [T("Velours"), "#4a0c1c", "#f6d9da"],
};
let theme = "actuel";
try { if (Object.hasOwn(THEMES, localStorage.theme)) theme = localStorage.theme; } catch {}
function poserTheme(k) {
  theme = k; document.documentElement.dataset.theme = k;
  document.querySelectorAll('meta[name="theme-color"]').forEach((m, i) => m.content = THEMES[k][i + 1]);
}
poserTheme(theme);
function choisirTheme(k) {
  if (!Object.hasOwn(THEMES, k)) return;
  poserTheme(k);
  try { localStorage.theme = k; } catch { dire(T("Ce navigateur ne garde pas le choix pour la prochaine fois.")); }
  dessiner();
}
const vueThemes = () => `<section class="etroit">${h2(T("Apparence"))}<div class="themes" role="group" aria-label="${T`Apparence`}">${Object.entries(THEMES).map(([k, [n]]) =>
  `<button data-theme-choix="${k}" aria-pressed="${k === theme}"><span class="apercu ${k}" aria-hidden="true"><i></i><i></i><i></i></span>${n}</button>`).join("")}</div></section>`;
// « Verre teinté » : le fond prend les couleurs de l'image du moment, celle de la fiche ouverte, de la prochaine sortie ou du dernier arrivé
function teinter() {
  const f = laFiche(), u = f && F[f.cle]?.fond ? `https://image.tmdb.org/t/p/w300${F[f.cle].fond}` : (D.sorties?.[0]?.fond || D.arrives?.[0]?.fond || "").replace("/w1280/", "/w300/"), a = $("#ambiance");
  if (theme === "verre" && u && a.getAttribute("src") !== u) a.src = u;
}
