"use strict";
// La recherche d'un film, d'une série ou d'un livre. Partage les outils de app.js, chargé juste après.
let cherche = "", attente = 0;
// ---------- recherche : un genre à la fois
const GENRES = {movie: [T("Film"), T("Titre du film")], tv: [T("Série"), T("Titre de la série")], livre: [T("Livre"), T("Titre ou auteur")]};
let quoiChercher = "movie";
try { if (GENRES[localStorage.chercher]) quoiChercher = localStorage.chercher; } catch {}
const trouves = new Map(), cleCherche = () => quoiChercher + ":" + cherche;
const ETATS = {la: ["ok", T("Déjà là")], partie: ["ok", T("En partie là")], demande: ["doux", T("Demandé")]};
const carteTitre = x => { const [c, t] = ETATS[x.etat] || ["doux", x.annee || T("À demander")];
  return `<a class="affiche" href="#fiche/${x.genre}/${x.tmdb}">${x.affiche ? `<img src="https://image.tmdb.org/t/p/w342${e(x.affiche)}" alt="" loading="lazy">` : `<span class="vide"></span>`}<span class="t">${e(x.titre)}</span><span class="${c}">${e(t)}</span></a>`; };
function vueChercher() {
  const genres = Object.entries(GENRES).filter(([k]) => k !== "livre" || D.modules?.livres);
  if (D.modules && !genres.some(([k]) => k === quoiChercher)) quoiChercher = "movie";
  return `<header><h1>${T`Chercher`}</h1></header><div class="cherche"><div class="saisie"><label for="champ">${svg('<circle cx="11" cy="11" r="6.500"/><path d="M16 16l4.500 4.500"/>', 22)}</label><input id="champ" type="search" enterkeyhint="search" autocomplete="off" autocorrect="off" spellcheck="false" placeholder="${GENRES[quoiChercher][1]}" aria-label="${GENRES[quoiChercher][1]}" value="${e(cherche)}"><button id="effacer" aria-label="${T`Effacer`}">${svg('<path d="M7 7l10 10M17 7L7 17"/>', 20)}</button></div>
    <div class="choixgenre glisse n${genres.length}" id="types" role="group" aria-label="${T`Que chercher`}">${genres.map(([k, [t]]) => `<button id="genre-${k}" data-genre="${k}" aria-pressed="${k === quoiChercher}">${t}</button>`).join("")}</div></div>
    <div id="trouve" class="etroit" aria-live="polite">${cherche ? resultats() : ""}</div>`;
}
function resultats() {
  const r = trouves.get(cleCherche());
  if (cherche.length < 2) return "";
  if (!r) return `<p class="doux">${T`Recherche`}</p>`;
  if (r.erreur) return `<p class="souci">${e(r.erreur)}</p>`;
  if (r.livres) return r.livres.length + r.items.length ? `<div class="mur">${r.livres.map(b => carteLivre(b, T("Déjà là"))).join("")}${r.items.map(b => carteLivre(b)).join("")}</div>` : `<p class="doux">${T`Rien trouvé. Essaie avec un seul mot du titre, ou le nom de l'auteur.`}</p>`;
  return r.titres.length ? `<div class="mur">${r.titres.map(carteTitre).join("")}</div>` : `<p class="doux">${T`Rien trouvé. Essaie avec moins de mots, ou le titre original.`}</p>`;
}
function lancer(delai) {
  clearTimeout(attente);
  if (cherche.length < 2) return;
  attente = setTimeout(async () => {
    const cle = cleCherche(), q = encodeURIComponent(cherche); let r;
    try { r = await api(quoiChercher === "livre" ? `livres?q=${q}` : `chercher?genre=${quoiChercher}&q=${q}`); }
    catch (x) { if (x.connexion) return entrer(); if (trouves.get(cle)?.erreur === undefined && trouves.has(cle)) return; r = {erreur: x.dit ? x.message : T("La recherche ne répond pas, réessaie.")}; }
    trouves.set(cle, r);
    if (cle === cleCherche() && onglet() === "chercher") dessiner();
  }, delai);
}
document.addEventListener("input", ev => {
  if (ev.target.id !== "champ") return;
  cherche = ev.target.value.trim(); dessiner(); lancer(400);
});
// changer de genre ou effacer pendant la frappe ne ferme pas le clavier
page.addEventListener("mousedown", ev => { if (document.activeElement?.id === "champ" && ev.target.closest(".cherche button")) ev.preventDefault(); });
page.addEventListener("click", ev => { if (!ev.target.closest("#effacer")) return; const c = $("#champ"); c.value = ""; c.dispatchEvent(new Event("input", {bubbles: true})); c.focus(); });
document.addEventListener("keydown", ev => { if (ev.target.id === "champ" && ev.key === "Enter") ev.target.blur(); });

page.addEventListener("click", ev => {
  const b = ev.target.closest("[data-genre]");
  if (!b) return;
  quoiChercher = b.dataset.genre;
  try { localStorage.chercher = quoiChercher; } catch {}
  dessiner(); lancer(0);
});
