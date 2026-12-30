"use strict";
const $ = s => document.querySelector(s), page = $("#page"), annonce = $("#annonce");
const e = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const svg = (p, t = 24) => `<svg aria-hidden="true" width="${t}" height="${t}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${p}</svg>`;
const ONGLETS = rangerOnglets({
  accueil: [T("Accueil"), '<path d="M4 11l8-7 8 7v8a1 1 0 0 1-1 1h-4v-6H9v6H5a1 1 0 0 1-1-1z"/>'],
  demandes: [T("Demandes"), '<path d="M4 13l3-8h10l3 8v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1z"/><path d="M4 13h5a3 3 0 0 0 6 0h5"/>'],
  chercher: [T("Chercher"), '<circle cx="11" cy="11" r="6.500"/><path d="M16 16l4.500 4.500"/>'],
  transferts: [T("Transferts"), '<path d="M8 4v16M4 8l4-4 4 4M16 20V4M12 16l4 4 4-4"/>'],
  famille: [T("Famille"), '<circle cx="9" cy="8" r="3.200"/><path d="M3.500 19a5.500 5.500 0 0 1 11 0M16 5.200a3 3 0 0 1 0 5.600M17.500 14.200a5.500 5.500 0 0 1 3 4.800"/>'],
});
let D = {}, vu = 0, horsLigne = false, enCours = false, minuteur, occupe = new Set();
try { const g = JSON.parse(localStorage.pantouflarr || "null"); if (g) [D, vu] = [g.D, g.vu]; } catch {}

const num = (x, d = 1) => x.toLocaleString(LOCALE, {maximumFractionDigits: x < 10 ? d : 0});
const taille = o => o >= 2 ** 40 ? [num(o / 2 ** 40), T("To")] : o >= 2 ** 30 ? [num(o / 2 ** 30), T("Go")] : [Math.max(1, Math.round(o / 2 ** 20)), T("Mo")];
const jourDe = d => new Date(d.getFullYear(), d.getMonth(), d.getDate());
function jour(iso) {
  const d = new Date(iso), n = Math.round((jourDe(d) - jourDe(new Date())) / 864e5);
  if (n === 0) return T("aujourd'hui");
  if (n === 1) return T("demain");
  if (n === -1) return T("hier");
  if (n < 0 && n > -7) return d.toLocaleDateString(LOCALE, {weekday: "long"});
  if (n > 0) return d.toLocaleDateString(LOCALE, {weekday: "short", day: "numeric", month: "long"});
  return d.toLocaleDateString(LOCALE, {day: "numeric", month: "short", ...(n < -300 ? {year: "numeric"} : {})});
}
// adresse d'une fiche : #fiche/movie/945961 ou #fiche/tv/2316/3 (saison d'où l'on vient)
const laFiche = () => { const m = location.hash.match(/^#fiche\/(movie|tv)\/(\d+)(?:\/(\d+))?$/); return m && {genre: m[1], id: +m[2], saison: m[3], cle: `${m[1]}/${m[2]}`}; };
const onglet = () => laFiche() ? "fiche" : leLivre() && D.modules?.livres !== false ? "livre" : location.hash === "#noter" && D.modules?.notes !== false ? "noter" : location.hash === "#profil" ? "profil" : ongletDe(location.hash.slice(1));
const ongletDe = h => mesOnglets().includes(h) ? h : "accueil";
const h2 = t => `<h2>${t}</h2>`;
const panne = quoi => `<p class="doux">${T`${quoi} ne répond pas pour l'instant.`}</p>`;
const bloc = (titre, d, quoi, f, plus = "") => d === undefined ? "" : `<section class="${plus}">${h2(titre)}${d === null ? panne(quoi) : f(d)}</section>`;
const lignes = l => `<ul class="lignes">${l.join("")}</ul>`;

// ce qui se regarde en ce moment, pour l'administrateur
const enCeMoment = () => (D.regarde || []).map(x => {
  const titre = `<b>${e(x.titre)}</b>`;
  const t = `${svg(x.pause ? '<path d="M9 6v12M15 6v12"/>' : '<path d="M8 5.500l10 6.500-10 6.500z"/>', 15)}<span>${x.pause ? T`${e(x.qui)} a mis en pause ${titre}` : T`${e(x.qui)} regarde ${titre}`}${x.detail ? `, ${e(x.detail)}` : ""}</span>`;
  return x.lien ? `<a class="direct" href="${e(x.lien)}">${t}</a>` : `<p class="direct">${t}</p>`;
}).join("");
// ce qui sort bientôt, d'après Sonarr et Radarr
function sorties() {
  if (!D.sorties?.length) return "";
  const [a, ...r] = D.sorties;
  return `<section>${h2(T("Prochaine sortie"))}<a class="une" href="${e(a.lien)}">${a.fond ? `<img src="${e(a.fond)}" alt="">` : ""}<span><span><strong>${e(a.titre)}</strong>${e(a.detail)}</span><b>${jour(a.quand)}</b></span></a>${
    r.length ? lignes(r.map(x => `<li><a class="ligne" href="${e(x.lien)}"><span class="m"><span class="t">${e(x.titre)}</span><span class="doux petit">${e(x.detail)}</span></span><span class="d">${jour(x.quand)}</span></a></li>`)) : ""}</section>`;
}
// sans sortie prévue, le dernier arrivé en grand s'il a une image large, les autres à la suite
function arrives() {
  const l = D.arrives, [a, ...b] = l || [];
  if (!a?.fond || D.sorties?.length) return bloc(T("Derniers arrivés"), l, "Jellyfin", () => a ? rail(l) : `<p class="doux">${T`Rien pour l'instant.`}</p>`);
  return `<section>${h2(T("Dernier arrivé"))}<a class="une" href="${e(a.lien)}"><img src="${e(a.fond)}" alt=""><span><span><strong>${e(a.titre)}</strong>${e(a.detail || "")}</span><b>${jour(a.quand)}</b></span></a></section>${b.length ? `<section>${h2(T("Juste avant"))}${rail(b)}</section>` : ""}`;
}
const rail = l => `<div class="rail">${l.map(x => `<a class="affiche" href="${e(x.lien)}"><img src="${e(x.affiche)}" alt="" loading="lazy"><span class="t">${e(x.titre)}</span><span class="doux">${e(x.detail || jour(x.quand))}</span></a>`).join("")}</div>`;
// films, séries et livres dans une seule liste
const demandes = () => [...(D.demandes || []), ...(D.livres?.demandes || []).map(x => ({...x, livre: true}))].sort((a, b) => (b.genre === "attente") - (a.genre === "attente") || new Date(b.quand) - new Date(a.quand));
const lignesDemandes = l => lignes(l.map(x => x.livre ? demandeLivre(x) : demande(x)));
const demande = x => `<li><a class="ligne" href="${e(x.lien)}">${x.affiche ? `<img src="${e(x.affiche)}" alt="" loading="lazy">` : `<span class="sans"></span>`}<span class="m"><span class="t">${e(x.titre)}</span><span class="doux petit">${e([estAdmin() && x.qui, x.saisons, jour(x.quand)].filter(Boolean).join(", "))}</span></span>${x.genre === "attente" ? "" : `<span class="d ${x.genre === "neutre" ? "" : x.genre}">${e(x.etat)}</span>`}</a>${
  x.genre === "attente" ? `<div class="choix"><button class="bouton plein" data-id="${x.id}" data-r="approve" ${occupe.has(x.id) ? "disabled" : ""}>${T`Accepter`}</button><button class="bouton" data-id="${x.id}" data-r="decline" ${occupe.has(x.id) ? "disabled" : ""}>${T`Refuser`}</button></div>` : ""}</li>`;
const infuse = (genre, id, saison) => `infuse://${genre === "tv" ? "series" : "movie"}/${id}${saison ? "-" + saison : ""}`;
// regarder un titre présent : l'administrateur va droit dans Infuse s'il l'a choisi, les autres ouvrent Jellyfin d'abord
const boutonsVoir = (genre, tmdb, item, saison, plein) => {
  const l = [...(D.liens?.jellyfin ? [["Jellyfin", lienJellyfin(item)]] : []), ...(D.liens?.infuse ? [["Infuse", infuse(genre, tmdb, saison)]] : [])];
  if (estAdmin()) l.reverse();
  return l.map(([nom, u], i) => `<a class="bouton ${i || !plein ? "" : "plein"}" href="${u}">${i ? nom : T`Voir sur ${nom}`}</a>`);
};
const boutonDemander = (id, titre, plein) => { const o = occupe.has("movie/" + id); return `<button class="bouton ${plein ? "plein" : ""}" data-demander="${id}" data-titre="${e(titre)}" ${o ? "disabled" : ""}>${o ? T("Envoi") : T("Demander")}</button>`; };
const enListe = l => l.length < 2 ? l.join("") : l.slice(0, -1).join(", ") + T(" et ") + l[l.length - 1];
const saisonsDites = l => l.length === 1 ? T`saison ${l[0]}` : T`saisons ${enListe(l)}`;
const lienJellyfin = id => `${D.liens.jellyfin}/web/#/details?id=${e(id)}`;
const F = {}, N = {}, coche = {}, deplies = new Set();
function vueFiche() {
  const q = laFiche(), f = F[q.cle], n = N[q.cle], film = q.genre === "movie";
  const retour = boutonRetour(), chef = estAdmin();
  if (!f || f.erreur) return `${retour}<header><h1>${f ? T("Fiche indisponible") : T("Chargement")}</h1>${f ? `<p class="doux">${e(f.erreur)}</p>` : ""}</header>`;
  const quand = f.arrive ? jour(f.arrive) : "";
  const absentes = f.ferme ? [] : (f.saisons || []).filter(s => s.etat === "absente" || s.etat === "partie"), choix = [...(coche[q.cle] || [])].filter(k => absentes.some(s => s.n === k)).sort((a, b) => a - b);
  // boutons
  const boutons = [];
  if (f.present && !f.ferme) {
    boutons.push(...boutonsVoir(q.genre, q.id, f.item, f.la?.[q.saison] ? q.saison : "", true).slice(0, chef ? 1 : 2));
  } else if (f.present === false && film) boutons.push(f.demande ? `<span class="bouton fixe">${T`Déjà demandé`}</span>` : boutonDemander(q.id, f.titre, true));
  // la page du titre là où on le note
  const carnet = D.modules?.notes && carnetPour(q.genre), page = carnet && carnet.lien(q, n);
  if (page && (chef || carnet.etat(D.moi?.suivi || {}))) boutons.push(`<a class="bouton" href="${e(page)}">${carnet.nom}</a>`);
  // notes
  const cases = [];
  const note = (nom, v, sur, plus = "") => v != null && cases.push(`<div><span class="nb">${v}<small> ${sur}</small></span><span class="doux petit">${nom}${plus}</span></div>`);
  const dec = (x, d) => x.toLocaleString(LOCALE, {minimumFractionDigits: d, maximumFractionDigits: d});
  if (n?.noter?.note) note(T("Ta note"), (n.noter.note / 2).toLocaleString(LOCALE), "/ 5", n.noter.vu ? `, ${jour(n.noter.vu + "T12:00:00")}` : "");
  for (const [nom, v, sur] of n?.plus || []) note(e(nom), dec(v, 1), e(sur));
  if (n?.imdb != null) note("IMDb", dec(n.imdb, 1), "/ 10");
  if (f.tmdb_note != null && (!film || n && n.imdb == null)) note("TMDB", dec(f.tmdb_note, 1), "/ 10");
  if (n) { note("Rotten Tomatoes", n.critiques, "%"); note(T("Public RT"), n.public, "%"); }
  const notes = cases.length ? `<div class="notes">${cases.join("")}</div>` : n ? `<p class="doux">${T`Aucune note trouvée.`}</p>` : `<p class="doux">${T`Lecture des notes`}</p>`;
  // qui a vu
  const vu = (f.vus || []).filter(v => v.etat !== "non").sort((a, b) => (b.quand || "").localeCompare(a.quand || "")), pas = (f.vus || []).filter(v => v.etat === "non").map(v => v.nom);
  const ligneVu = v => { const pct = film ? v.pct : v.total ? Math.round(v.vus / v.total * 100) : 0;
    return `<li><div class="ligne"><span class="m"><span class="t">${e(v.nom)}</span><span class="doux petit r">${film ? v.etat === "vu" ? T("Vu en entier") : T`Arrêté à ${v.pct} %` : T`${pluriel(v.vus, "épisode")} sur ${v.total}` + (v.dernier ? T`, dernier : ${e(v.dernier)}` : "")}</span>${v.etat === "encours" ? `<span class="jauge avance" role="img" aria-label="${pourCent(pct)}"><i data-l="${pct}"></i></span>` : ""}</span><span class="d ${v.etat === "vu" ? "ok" : "doux"}">${v.quand ? jour(v.quand) : v.etat === "vu" ? T("Vu") : ""}</span></div></li>`; };
  const vues = f.present && !chef ? vu.length ? `<section>${h2(T("Où tu en es"))}${lignes(vu.map(ligneVu))}</section>` : "" : f.present ? `<section>${h2(T("Qui l'a vu"))}${vu.length ? lignes(vu.map(ligneVu)) : ""}${pas.length ? `<p class="doux">${vu.length ? T`Pas encore : ${e(enListe(pas))}` : T("Personne pour l'instant.")}</p>` : ""}</section>` : "";
  // demandes
  const demandes = !chef && !f.demandes.length ? "" : `<section>${h2(chef ? T("Qui l'a demandé") : T("Ta demande"))}${f.demandes.length ? lignes(f.demandes.map(d => `<li><div class="ligne"><span class="m"><span class="t">${e(d.qui)}</span><span class="doux petit">${e([d.saisons.length ? saisonsDites(d.saisons) : "", jour(d.quand)].filter(Boolean).join(", ")).replace(/^s/, "S")}</span></span><span class="d ${d.genre === "neutre" || d.genre === "attente" ? "" : d.genre}">${e(d.etat)}</span></div></li>`)) : `<p class="doux">${T`Aucune demande dans Seerr.`}</p>`}</section>`;
  // saisons
  const mots = {la: T("Sur Jellyfin"), demandee: T("Demandée"), partie: T("Incomplète"), absente: ""};
  const saisons = f.saisons?.length ? `<section>${h2(T("Saisons"))}${lignes(f.saisons.map(s => { const c = s.etat === "absente" || s.etat === "partie";
    const texte = `<span class="m"><span class="t">${T`Saison ${s.n}`}</span><span class="doux petit">${e([s.annee, s.ici && s.ici < s.episodes ? T`${s.ici} épisodes sur ${s.episodes}` : pluriel(s.episodes, "épisode")].filter(Boolean).join(", "))}</span></span>`;
    return `<li>${c ? `<button class="ligne choisir" data-saison="${s.n}" aria-pressed="${choix.includes(s.n)}">${texte}<span class="d">${mots[s.etat]}</span><span class="case" aria-hidden="true">${choix.includes(s.n) ? svg('<path d="M5 12l5 5 9-10"/>', 18) : ""}</span></button>` : `<div class="ligne">${texte}<span class="d ${s.etat === "la" ? "ok" : ""}">${mots[s.etat]}</span></div>`}</li>`; }))}${
    absentes.length ? `<button class="bouton" data-demander-saisons ${!choix.length || occupe.has(q.cle) ? "disabled" : ""}>${occupe.has(q.cle) ? T("Envoi") : choix.length ? choix.length > 1 ? T`Demander les saisons ${enListe(choix)}` : T`Demander la saison ${choix[0]}` : T("Choisis une saison à demander")}</button>` : ""}</section>` : "";
  // fichier
  const v = f.fichier, info = (k, t) => t ? `<div><dt class="doux">${k}</dt><dd>${e(t)}</dd></div>` : "";
  const infos = `<section>${h2(T("En détail"))}<dl>${info(film ? T("Réalisation") : T("Création"), enListe(f.de))}${info(T("Titre original"), f.original !== f.titre ? f.original : "")}${info(T("Sortie"), f.sortie ? new Date(f.sortie + "T12:00:00").toLocaleDateString(LOCALE, {day: "numeric", month: "long", year: "numeric"}) : "")}${!film ? info(T("Statut"), f.finie ? T("Terminée") : T("En cours")) : ""}${info(T("Sur le serveur"), f.arrive ? quand === T("hier") || quand === T("aujourd'hui") ? T`Depuis ${quand}` : T`Depuis le ${new Date(f.arrive).toLocaleDateString(LOCALE, {day: "numeric", month: "long", year: "numeric"})}` : "")}${v ? info(T("Image"), v.video) + info(T("Langues"), v.audio.join(", ")) + info(T("Sous-titres"), v.sous.join(", ")) + info(T("Poids"), taille(v.taille).join(" ") + (v.nb > 1 ? T` pour ${v.nb} épisodes` : "")) : ""}</dl></section>`;
  const casting = f.acteurs.length ? `<section>${h2(T("Distribution"))}<div class="rail gens">${f.acteurs.map(a => `<div>${a.photo ? `<img src="https://image.tmdb.org/t/p/w185${e(a.photo)}" alt="" loading="lazy">` : `<span class="rond"></span>`}<span class="t">${e(a.nom)}</span><span class="doux">${e(a.role)}</span></div>`).join("")}</div></section>` : "";
  return `${retour}<div class="fiche"><div class="entete">${f.fond ? `<img class="fond" src="https://image.tmdb.org/t/p/w1280${e(f.fond)}" alt="">` : ""}<div class="qui">${f.affiche ? `<img src="https://image.tmdb.org/t/p/w342${e(f.affiche)}" alt="">` : ""}<div><h1>${e(f.titre)}</h1><p class="doux">${e([f.annee, f.duree && dureeFilm(f.duree), film ? "" : pluriel(f.saisons.length, "saison")].filter(Boolean).join(", "))}<br>${e(f.genres.join(", "))}</p></div></div></div>
    ${boutons.length ? `<div class="actions">${boutons.join("")}</div>` : ""}${f.ferme ? `<p class="doux">${T`Déjà sur le serveur, dans une bibliothèque qui ne t'est pas ouverte.`}</p>` : ""}${f.present === null ? panne("Jellyfin") : ""}
    <div class="deux"><div>${`<section>${h2(T("Notes"))}${notes}${noterFiche(q, f, n)}</section>`}${vues}${demandes}${saisons}</div><div>${f.resume ? `<section>${h2(T("Résumé"))}<p>${e(f.resume)}</p>${f.bande ? `<a class="bouton" href="${e(f.bande)}">${T`Bande-annonce`}</a>` : ""}</section>` : ""}${infos}</div></div>${casting}</div>`;
}
async function chargerFiche(relire) {
  const q = laFiche();
  if (!q) return;
  const lire = async (quoi, ou) => { try { ou[q.cle] = await api(`${quoi}?genre=${q.genre}&id=${q.id}${relire === true && quoi === "notes" ? "&relire=1" : ""}`); } catch (x) { if (x.connexion) return entrer(); if (!ou[q.cle]) ou[q.cle] = {erreur: x.dit ? x.message : T("Le serveur ne répond pas, réessaie.")}; } if (laFiche()?.cle === q.cle) dessiner(); };
  await Promise.all([lire("fiche", F), lire("notes", N)]);
}
async function demander(genre, id, titre, saisons) {
  const cle = `${genre}/${id}`;
  if (occupe.has(cle)) return;
  occupe.add(cle); dessiner();
  try {
    const r = await api("demander", {genre, id, ...(saisons ? {saisons} : {})});
    if (r.attente) dire(T`« ${titre} » demandé, en attente d'accord`); else
    dire(saisons ? T`« ${titre} », ${saisonsDites(saisons)} : demande envoyée` : T`« ${titre} » demandé, la recherche est lancée`);
    greffons.forEach(x => x.demande?.(genre, id));
    if (F[cle] && !F[cle].erreur) { F[cle].demande = true; F[cle].saisons?.forEach(s => { if (saisons?.includes(s.n)) s.etat = "demandee"; }); }
    delete coche[cle];
  } catch (x) { if (x.connexion) return entrer(); dire(x.dit ? x.message : T("La demande n'est pas partie, réessaie.")); }
  occupe.delete(cle); dessiner();
  if (laFiche()) chargerFiche(); else charger();
}
const VUES = {
  chercher: vueChercher,
  fiche: vueFiche,
  accueil: () => {
    const l = demandes(), att = l.filter(x => x.genre === "attente"), reste = l.filter(x => x.genre !== "attente"), n = reste.filter(x => x.genre === "neutre" && x.brut !== 3).length;
    const sous = horsLigne ? T`Hors ligne, dernier état connu ${jour(vu)}` : att.length ? T`${pluriel(att.length, "demande")} à approuver` : n ? T`${pluriel(n, "demande")} en cours` : T("Rien en attente");
    const tete = estAdmin() && D.modules?.applis && !horsLigne ? enteteServeur() : `<header><h1>${T`Bonjour ${e(D.moi?.nom || "")}`}</h1><p class="doux">${sous}</p>${horsLigne ? "" : enCeMoment()}</header>`;
    return `${tete}<div class="deux"><div>${att.length ? `<section class="approuver">${h2(T("À approuver"))}${lignesDemandes(att)}</section>` : ""}${sorties()}${arrives()}${derniersLivres()}</div><div>${estAdmin() ? chiffres() + aRegler() : ""}${greffes("accueil")}${rappelNoter()}${
      D.demandes === null && !l.length ? `<section>${h2(T("Demandes"))}${panne("Seerr")}</section>` : `<section>${h2(estAdmin() ? T("Demandes") : T("Tes demandes"))}${reste.length ? lignesDemandes(reste.slice(0, 4)) : `<p class="doux">${D.modules?.demandes_livres ? T("Rien pour l'instant. Trouve un film, une série ou un livre à demander.") : T("Rien pour l'instant. Trouve un film ou une série à demander.")}</p><a class="bouton" href="#chercher">${T`Chercher`}</a>`}${reste.length > 4 ? `<a class="bouton" href="#demandes">${T`Toutes les demandes`}</a>` : ""}</section>`}${estAdmin() ? partages() : raccourcisMembre()}</div></div>${estAdmin() ? lanceur() : ""}`;
  },
  demandes: () => {
    const l = demandes(), n = l.filter(x => x.genre === "attente").length;
    const sous = D.demandes === undefined ? T("Chargement") : D.demandes === null ? T("Seerr ne répond pas pour l'instant") : !l.length ? T("Rien pour l'instant. Trouve un titre dans Chercher pour le demander.") : !estAdmin() ? T("Tout ce que tu as demandé") : n ? T`${n} à approuver` : T("Rien à approuver");
    return `<header><h1>${T`Demandes`}</h1><p class="doux">${sous}</p></header><div class="etroit colonne">${l.length ? lignesDemandes(l) : ""}</div>`;
  },
  famille: vueGestion,
  transferts: vueTransferts,
  livre: vueLivre,
  noter: vueNoter,
  profil: vueProfil,
  ...Object.fromEntries(greffons.filter(x => x.onglet).map(x => [x.onglet, x.vue])),
};

let dernier = "";
const dureeFilm = m => m < 60 ? T`${m} min` : m % 60 ? T`${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}` : T`${m / 60} h`;
// met à jour des boutons sans les recréer
function actualiser(ici, html) {
  const t = document.createElement("template"); t.innerHTML = html;
  [...t.content.firstElementChild.children].forEach((x, i) => {
    const y = ici.children[i];
    for (const a of ["aria-current", "aria-pressed"]) x.hasAttribute(a) ? y.setAttribute(a, x.getAttribute(a)) : y.removeAttribute(a);
    if (y.innerHTML !== x.innerHTML) y.innerHTML = x.innerHTML;
  });
}
function dessiner() {
  if (greffeOnglet(onglet())?.fige?.()) return;
  const o = onglet(), att = demandes().filter(x => x.genre === "attente").length, ici = estDetail(o) ? venu : o;
  // un formulaire en cours de saisie ne doit pas être effacé par un rafraîchissement
  if (o === dessiner.avant && [...document.querySelectorAll("[data-saisie] :is(input:not([hidden]),textarea)")].some(x => x.value || x === document.activeElement)) return;
  const nav = `<nav class="onglets verre glisse n${mesOnglets().length}" aria-label="${T`Navigation`}">${mesOnglets().map(k => [k, k === "famille" && mesVolets().length > 1 ? [T("Admin"), '<path d="M4 7h9M19 7h1M4 17h1M11 17h9"/><circle cx="16" cy="7" r="2.500"/><circle cx="8" cy="17" r="2.500"/>'] : ONGLETS[k]]).map(([k, [n, i]]) =>
    `<a href="#${k}" ${k === ici ? 'aria-current="page"' : ""}>${svg(i)}${n}${k === "demandes" && att ? `<span class="pastille" aria-label="${T`${att} à approuver`}">${att}</span>` : ""}</a>`).join("")}</nav>`;
  const vue = (estDetail(o) ? "" : boutonProfil()) + VUES[o](), html = nav + vue;
  teinter(); annoncerFaits();
  if (html === dernier) return;
  // garder la position du rail d'affiches et l'élément actif d'un rafraîchissement à l'autre
  const rails = [...document.querySelectorAll(".rail")].map(x => x.scrollLeft), actif = document.activeElement, cle = actif?.getAttribute?.("href"), id = actif?.dataset?.id, th = actif?.dataset?.themeChoix, r = actif?.dataset?.r, sai = actif?.dataset?.saison, ret = "retour" in (actif?.dataset || {});
  // la barre reste en place d'un écran à l'autre : c'est ce qui laisse glisser la bulle
  if ($(".onglets")?.children.length !== mesOnglets().length) page.innerHTML = `${nav}<main></main>`;
  else actualiser($(".onglets"), nav);
  const main = $("main");
  if (o === "chercher" && $("#champ")) { // le champ de recherche reste en place, sinon le clavier se ferme à chaque lettre
    const t = document.createElement("template"); t.innerHTML = html;
    actualiser($("#types"), t.content.querySelector("#types").outerHTML);
    $("#trouve").innerHTML = t.content.querySelector("#trouve").innerHTML;
    for (const k of ["placeholder", "aria-label"]) $("#champ").setAttribute(k, t.content.querySelector("#champ").getAttribute(k));
  } else main.innerHTML = vue;
  dernier = html;
  document.querySelectorAll("[data-l]").forEach(i => i.style.width = i.dataset.l + "%");
  if (o === dessiner.avant) document.querySelectorAll(".rail").forEach((x, i) => { if (rails[i]) x.scrollLeft = rails[i]; });
  dessiner.avant = o;
  if (actif?.isConnected && actif !== document.body) return;
  const cible = actif?.dataset?.deplier ? [...document.querySelectorAll("[data-deplier]")].find(b => b.dataset.deplier === actif.dataset.deplier) : actif?.id ? document.getElementById(actif.id) : th ? $(`[data-theme-choix="${th}"]`) : ret ? $("[data-retour]") : sai ? $(`[data-saison="${sai}"]`) : id ? $(`button[data-id="${id}"][data-r="${r}"]`) : cle ? [...document.querySelectorAll("a")].find(a => a.getAttribute("href") === cle) : null;
  cible?.focus({preventScroll: true});
}
function dire(t) { annonce.textContent = t; clearTimeout(dire.t); dire.t = setTimeout(() => annonce.textContent = "", 5000); }

async function api(chemin, corps) {
  const r = await fetch("api/" + chemin, corps ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(corps)} : {signal: AbortSignal.timeout(40000)});
  const d = await r.json().catch(() => ({}));
  if (r.status === 401) throw Object.assign(new Error("connexion"), {connexion: true});
  if (!r.ok) throw Object.assign(new Error(d.erreur || T("Le serveur ne répond pas.")), {dit: true});
  return d;
}
function garder() { vu = Date.now(); try { localStorage.pantouflarr = JSON.stringify({D: {...D, famille: undefined, place: undefined, transferts: undefined, applis: undefined}, vu}); } catch {} }
let demandesA = 0;
async function charger() {
  clearTimeout(minuteur);
  if (enCours) return;
  enCours = true;
  const debut = Date.now();
  try {
    const d = await api("etat" + ({famille: `?blocs=${leVolet()},demandes,livres`, transferts: "?blocs=transferts,regler,demandes,livres", noter: "?blocs=noter,demandes,livres", accueil: ""}[onglet()] ?? `?blocs=${[...greffeOnglet(onglet())?.blocs || [], "demandes", "livres"]}`));
    if (debut < demandesA) delete d.demandes; // une réponse vient d'être donnée : cet état est déjà ancien
    if (debut < reglerA) delete d.regler;
    Object.assign(D, d); horsLigne = false; garder(); dessiner();
  } catch (x) {
    if (x.connexion) { enCours = false; return entrer(); }
    horsLigne = true; if (vu) dessiner(); else page.innerHTML = `<main><header><h1>${T`Hors ligne`}</h1><p class="doux">${T`Le serveur ne répond pas. Nouvel essai dans quelques secondes.`}</p></header></main>`;
  }
  enCours = false;
  if (!document.hidden) minuteur = setTimeout(charger, enTravaux() || onglet() === "livre" && enRoute() ? 4000 : {transferts: 5000, famille: 30000, profil: 120000, fiche: 120000, chercher: 60000}[onglet()] || (greffeOnglet(onglet()) ? 120000 : 20000));
}
function entrer() {
  D = {}; cherche = ""; trouves.clear(); garde.clear(); [F, N, coche, L, A, saisie, anciens].forEach(o => Object.keys(o).forEach(k => delete o[k])); vu = 0; dernier = ""; localStorage.removeItem("pantouflarr"); clearTimeout(minuteur);
  mdpOuvert = false;
  if (codeInvite()) return inscrire();
  page.innerHTML = `<main><form class="porte"><header><h1>${T`Pantouflarr`}</h1><p class="doux">${T`Ton prénom et ton mot de passe Jellyfin.`}</p></header>
    <label>${T`Prénom`}<input name="nom" autocomplete="username" autocapitalize="none" autocorrect="off" spellcheck="false" required></label>
    <label>${T`Mot de passe`}<input name="mdp" type="password" autocomplete="current-password" required></label>
    <button class="bouton plein">${T`Se connecter`}</button><p class="souci" role="alert"></p><a class="lien" href="#invitation">${T`J'ai un code d'invitation`}</a></form></main>`;
  $("form.porte").onsubmit = async ev => {
    ev.preventDefault();
    const f = ev.target, b = f.querySelector("button"), m = f.querySelector("[role=alert]");
    b.disabled = true; m.textContent = "";
    try { await api("connexion", {nom: f.nom.value, mdp: f.mdp.value}); entre(); }
    catch (x) { m.textContent = x.dit ? x.message : T("Le serveur ne répond pas, réessaie."); b.disabled = false; }
  };
}
function entre() {
  page.innerHTML = `<main><header><h1>${T`Pantouflarr`}</h1><p class="doux">${T`Chargement`}</p></header></main>`;
  charger(); chargerFiche(); chargerLivre(); preparerNotifs();
}
page.addEventListener("click", async ev => {
  const b = ev.target.closest("button");
  if (!b) return;
  if (b.dataset.themeChoix) return choisirTheme(b.dataset.themeChoix);
  if (b.dataset.notifs) return reglerNotifs(b.dataset.notifs);
  if ("sortir" in b.dataset) { try { await api("sortir", {}); entrer(); } catch (x) { x.connexion ? entrer() : dire(T("La déconnexion n'est pas passée, réessaie.")); } return; }
  if ("retour" in b.dataset) return parcours ? history.back() : void (location.hash = venu);
  if (b.dataset.demander) return demander("movie", +b.dataset.demander, b.dataset.titre);
  if (b.dataset.saison) { const q = laFiche(), l = coche[q.cle] ||= new Set(), k = +b.dataset.saison; l.has(k) ? l.delete(k) : l.add(k); return dessiner(); }
  if ("demanderSaisons" in b.dataset) { const q = laFiche(); return demander("tv", q.id, F[q.cle].titre, [...coche[q.cle]].sort((a, b) => a - b)); }
  if (b.dataset.deplier) { const k = b.dataset.deplier; deplies.has(k) ? deplies.delete(k) : deplies.add(k); return dessiner(); }
  if (!b.dataset.id) return;
  const id = +b.dataset.id, x = D.demandes.find(d => d.id === id), oui = b.dataset.r === "approve";
  if (!oui && !confirm(T`Refuser « ${x.titre} », demandé par ${x.qui} ?`)) return;
  occupe.add(id); dessiner();
  try { const d = await api("demande", {id, reponse: b.dataset.r}); demandesA = Date.now(); if (d.demandes) D.demandes = d.demandes; dire(oui ? T`« ${x.titre} » accepté` : T`« ${x.titre} » refusé`); }
  catch (y) { if (y.connexion) return entrer(); dire(y.dit ? y.message : T("La réponse n'est pas passée, réessaie.")); }
  occupe.delete(id); dessiner(); charger();
});
// une image qui manque laisse un fond uni plutôt qu'une icône cassée
page.addEventListener("error", ev => { if (ev.target.tagName === "IMG") ev.target.style.visibility = "hidden"; }, true);
// retour d'une fiche : on retrouve l'écran d'avant, à la même hauteur
let venu = laFiche() ? "accueil" : estDetail(onglet()) ? "accueil" : onglet(), parcours = 0;
const hauteurs = {};
history.scrollRestoration = "manual";
addEventListener("scroll", () => { hauteurs[location.hash] = scrollY; }, {passive: true});
addEventListener("hashchange", ev => {
  if ($("form.porte")) return codeInvite() || /^#invitation/.test(new URL(ev.oldURL).hash) ? entrer() : undefined;
  const avant = new URL(ev.oldURL).hash, o = onglet(), detail = estDetail(o);
  if (o !== "profil") mdpOuvert = false;
  if (detail) parcours++; else { parcours = 0; venu = o; }
  const h = /^#(fiche|livre)\/|^#(profil|noter)$/.test(avant) && !detail ? hauteurs[location.hash] || 0 : 0;
  dessiner(); scrollTo(0, h); charger(); chargerFiche(); chargerLivre();
  if (o === "chercher") lancer(0); // une demande a pu partir entre-temps
});
document.addEventListener("visibilitychange", () => { if (document.hidden) clearTimeout(minuteur); else if (!$("form.porte")) charger(); });
if (vu && !codeInvite()) dessiner(); else page.innerHTML = `<main><header><h1>${T`Pantouflarr`}</h1><p class="doux">${T`Chargement`}</p></header></main>`;
charger(); chargerFiche(); chargerLivre(); preparerNotifs();
