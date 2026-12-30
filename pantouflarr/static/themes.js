"use strict";
// Appearance chosen on this device. Loaded before the page: it shows at once with the right theme.
// name, colour of the top of the screen in dark then in light (the other colours are in themes.css)
const THEMES = {
  current: [T("Current"), "#111214", "#f4f4f2"],
  glass: [T("Tinted glass"), "#2a2017", "#d9c8ae"],
  cinema: [T("Dark theatre"), "#000000", "#ffffff"],
  native: [T("iPhone native"), "#000000", "#f2f2f7"],
  velvet: [T("Velvet"), "#4a0c1c", "#f6d9da"],
};
let theme = "current";
try { if (Object.hasOwn(THEMES, localStorage.theme)) theme = localStorage.theme; } catch {}
function setTheme(k) {
  theme = k; document.documentElement.dataset.theme = k;
  document.querySelectorAll('meta[name="theme-color"]').forEach((m, i) => m.content = THEMES[k][i + 1]);
}
setTheme(theme);
function chooseTheme(k) {
  if (!Object.hasOwn(THEMES, k)) return;
  setTheme(k);
  try { localStorage.theme = k; } catch { tell(T("This browser will not remember the choice next time.")); }
  draw();
}
const themesView = () => `<section class="narrow">${h2(T("Appearance"))}<div class="themes" role="group" aria-label="${T`Appearance`}">${Object.entries(THEMES).map(([k, [n]]) =>
  `<button data-theme-choice="${k}" aria-pressed="${k === theme}"><span class="preview ${k}" aria-hidden="true"><i></i><i></i><i></i></span>${n}</button>`).join("")}</div></section>`;
// "Tinted glass": the background takes the colours of the current image, that of the open title, the next release or the latest arrival
function tint() {
  const f = currentDetails(), u = f && F[f.key]?.background ? `https://image.tmdb.org/t/p/w300${F[f.key].background}` : (D.releases?.[0]?.background || D.arrived?.[0]?.background || "").replace("/w1280/", "/w300/"), a = $("#backdrop");
  if (theme === "glass" && u && a.getAttribute("src") !== u) a.src = u;
}
