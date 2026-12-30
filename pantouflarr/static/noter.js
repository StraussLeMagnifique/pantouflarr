"use strict";
// Ce qu'on vient de voir, à enregistrer et noter (#noter), et les comptes Letterboxd et Refract du profil. Partage les outils de app.js.
const surIphone = /iPhone|iPad/.test(navigator.userAgent) || /Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1;
// les journaux où l'on note, dans l'ordre où ils se proposent. Une extension peut en ajouter un ou en changer un : `seul` (« movie » ou « tv »), `direct` (relié d'un geste, sans rien écrire),
// lien(q, n) vers la page du titre, `fait` (texte), et ce qu'il dessine lui-même : carte(x, tete, non, o), fiche(x, fermer, o), saisi(x)
const carnets = {letterboxd: {
  nom: "Letterboxd", seul: "movie", direct: true, etat: c => c.letterboxd && T("Relié"), pour: () => T("Pour tes films, avec l'appli iPhone"), question: T("Retirer Letterboxd ?"),
  apres: T("Choisis le film dans Letterboxd, enregistre-le, puis touche C'est fait."),
  lien: q => `https://letterboxd.com/tmdb/${q.id}`,
  saisi: x => { const a = $(`[data-lettre="${x.cle}"]`); if (a) a.href = lienLettre(x); },
  carte: (x, tete, non, o) => `<article class="anoter">${tete(vuLe(x))}${surIphone ? `<div class="puces">${puce(x, "aime", T("J'ai aimé"))}${puce(x, "revu", T("Déjà vu avant"))}</div>` : ""}
    <div class="actions">${boutonLettre(x, x.ouvert ? T("Rouvrir Letterboxd") : surIphone ? T("Enregistrer dans Letterboxd") : T("Ouvrir Letterboxd"))}</div>${
    x.ouvert ? `<p class="doux petit">${carnets.letterboxd.apres}</p><div class="actions"><button class="bouton" id="fait-${x.tmdb}" data-noter="fait" data-cle="${e(x.cle)}" ${o}>${T`C'est fait`}</button>${non}</div>`
      : `${surIphone ? "" : `<p class="doux petit">${T`Depuis l'iPhone, la date et la note sont remplies d'avance dans l'appli.`}</p>`}<div class="actions">${non}</div>`}</article>`,
  fiche: (x, fermer) => `${surIphone ? `<div class="puces">${puce(x, "aime", T("J'ai aimé"))}${x.jour ? puce(x, "journal", T`Ajouter au journal, ${jour(x.jour + "T12:00:00")}`) : ""}${x.jour && saisieDe(x).journal ? puce(x, "revu", T("Déjà vu avant")) : ""}</div>` : ""}
      <p class="doux petit">${x.journal ? T("Ce film est déjà dans ton journal. ") : ""}${surIphone ? T("Choisis le film dans Letterboxd et enregistre.") : T("Depuis l'iPhone, la note est remplie d'avance dans l'appli.")}</p>
      <div class="actions">${boutonLettre(x, surIphone ? T("Noter dans Letterboxd") : T("Ouvrir Letterboxd"))}</div><div class="actions">${fermer}</div>`,
}, refract: {
  nom: "Refract", etat: c => c.refract && T("Relié"), pour: c => c.letterboxd ? T("Pour tes séries") : T("Pour tes séries, et tes films sans Letterboxd"), label: T("Ta clé Refract"), attributs: 'type="password" maxlength="210" placeholder="rfk_"',
  aide: () => T("Dans l'appli Refract, ouvre les intégrations puis la page des accès et applis connectées, et crée une clé avec les droits library:read, history:write et ratings:write."),
  question: T("Retirer Refract ? La clé est effacée d'ici."),
  lien: (q, n) => q.genre === "tv" ? n?.refract || `https://getrefract.app/tv/${q.id}` : "",
}};
const mesCarnets = () => Object.entries(carnets);
const puce = (x, k, t) => `<button class="puce" id="${k}-${x.tmdb}" data-saisir="${k}" data-cle="${e(x.cle)}" aria-pressed="${saisieDe(x)[k]}">${t}</button>`;
const boutonLettre = (x, t) => `<a class="bouton plein" id="lettre-${x.tmdb}" data-lettre="${e(x.cle)}" href="${e(lienLettre(x))}">${t}</a>`;
// lien officiel de l'appli : le film s'y ouvre prêt à être enregistré dans le journal, à la bonne date
function lienLettre(x) {
  if (!surIphone) return `https://letterboxd.com/tmdb/${x.tmdb}`;
  const s = saisieDe(x), q = {name: x.nom, ...(x.jour && s.journal ? {date: x.jour, rewatch: s.revu} : {}), ...(s.aime ? {like: true} : {}), ...(s.note.film ? {rating: s.note.film / 2} : {})};
  return "letterboxd://x-callback-url/log?" + Object.entries(q).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");
}
const carnetPour = genre => mesCarnets().find(([, c]) => !c.seul || c.seul === genre)[1];
const estRelie = () => mesCarnets().some(([, c]) => c.etat(D.moi?.suivi || {}));
const saisie = {}; // titre -> {note: {film | serie | "2/4": 0 à 10}, aime, revu}
const saisieDe = x => saisie[(x.fiche ? "fiche:" : "") + x.cle + x.jour] ||= {note: {...x.deja}, aime: false, revu: x.revu, journal: !x.journal};
const anciens = {}; // titres notés depuis leur fiche, vus il y a longtemps
const aNoter = cle => onglet() === "fiche" ? anciens[cle] : D.noter.find(y => y.cle === cle);
const etoile = '<path d="M12 3.200l2.700 5.600 6.100.8-4.500 4.200 1.100 6.100L12 17l-5.400 2.900 1.100-6.100-4.500-4.200 6.100-.8z"/>';
const cinq = Array(5).fill(`<svg viewBox="0 0 24 24" aria-hidden="true">${etoile}</svg>`).join("");
const noteDite = n => n ? T`${(n / 2).toLocaleString(LOCALE)} sur 5` : T("Pas de note");
// on touche ou on glisse, demi-étoile par demi-étoile ; la réglette cachée sert au clavier et à VoiceOver
const etoiles = (x, quoi, nom) => { const n = saisieDe(x).note[quoi] || 0;
  return `<span class="etoiles"><span aria-hidden="true">${cinq}</span><span class="pleines" data-l="${n * 10}" aria-hidden="true">${cinq}</span><input type="range" min="0" max="10" step="1" value="${n}" id="n-${e(x.cle + "-" + quoi)}" data-etoiles="${e(x.cle)}" data-quoi="${quoi}" aria-label="${e(nom)}" aria-valuetext="${noteDite(n)}"></span>`; };
const vuLe = x => { const d = new Date(x.jour + "T12:00:00"), j = jour(d); return /^\d/.test(j) ? T`Vu le ${j}` : T`Vu ${j}`; };
const aFaire = () => (D.noter || []).filter(x => !x.fait);

function carteNoter(x) {
  const s = saisieDe(x), o = occupe.has("noter:" + x.cle) ? "disabled" : "", film = x.genre === "movie";
  const img = x.affiche ? `<img src="https://image.tmdb.org/t/p/w185${e(x.affiche)}" alt="">` : `<span class="sans"></span>`;
  const tete = plus => `<div class="tete"><a href="#fiche/${e(x.cle)}" tabindex="-1" aria-hidden="true">${img}</a><div><h2 class="titre">${e(x.titre)}</h2><p class="doux petit">${plus}</p>${film && !x.fait ? etoiles(x, "film", T`Ta note pour ${x.titre}`) : ""}</div></div>`;
  if (x.fait) return `<article class="anoter">${tete(`${vuLe(x)}<br><span class="ok">${carnets[x.vers]?.fait || T("Enregistré")}</span>`)}</article>`;
  const non = `<button class="bouton" id="non-${x.tmdb}" data-noter="ignorer" data-cle="${e(x.cle)}" ${o}>${T`Ne pas noter`}</button>`;
  if (carnets[x.vers]?.carte) return carnets[x.vers].carte(x, tete, non, o);
  const rang = (quoi, nom) => `<li><div class="ligne"><span class="m">${nom}</span>${etoiles(x, quoi, T`Ta note, ${nom}`)}</div></li>`;
  return `<article class="anoter">${tete(vuLe(x) + (film ? "" : `<br>${pluriel(x.episodes.length, "épisode")}`))}${film ? "" : lignes([...x.episodes.map(([a, b]) => rang(`${a}/${b}`, T`S${a} É${b}`)), rang("serie", T("Toute la série"))])}
    <div class="actions"><button class="bouton plein" id="refract-${x.tmdb}" data-noter="refract" data-cle="${e(x.cle)}" ${o}>${o ? T("Envoi") : T("Enregistrer dans Refract")}</button></div><div class="actions">${non}</div></article>`;
}
function vueNoter() {
  const l = D.noter, n = aFaire().length, relie = estRelie();
  return `${boutonRetour()}<header><h1>${T`À noter`}</h1><p class="doux">${l === undefined ? T("Chargement") : l === null ? T("Jellyfin ne répond pas pour l'instant.") : n ? T`${pluriel(n, "titre")} à enregistrer` : relie ? T("Rien à noter. Ce que tu regardes apparaît ici à la fin.") : T`Relie ${mesCarnets().map(([, c]) => c.nom).join(T(" ou "))} dans ton profil.`}</p></header>${
    l?.length ? `<div class="etroit anoters">${l.map(carteNoter).join("")}</div>` : ""}${relie || !D.moi ? "" : `<a class="bouton court" href="#profil">${T`Relier un compte`}</a>`}`;
}
// sur la fiche : noter un titre vu il y a longtemps, sans refaire l'historique
let noterIci = null;
function noterFiche(q, f, n) {
  const v = n?.noter, film = q.genre === "movie", cle = q.cle;
  if (!v) return "";
  const vu = (f.vus || []).find(y => y.nom.toLowerCase() === (D.moi?.nom || "").toLowerCase() && y.etat !== "non");
  if (!v.vers) return vu ? `<a class="bouton" href="#profil">${T`Relier ${carnetPour(q.genre).nom} pour noter`}</a>` : "";
  if (aFaire().some(x => x.cle === cle)) return `<a class="bouton plein" href="#noter">${T`Noter`}</a>`;
  const deja = v.note;
  if (noterIci !== cle) return `<button class="bouton" id="noter-ici" data-noter-ici="${cle}">${deja ? T("Changer ta note") : T("Noter")}</button>`;
  // un film fini à 1 h du matin est celui de la veille au soir
  const j = film && vu?.etat === "vu" && vu.quand ? new Date(new Date(vu.quand) - 4 * 36e5).toLocaleDateString("sv-SE") : null;
  const x = anciens[cle] = {fiche: true, vers: v.vers, cle, genre: q.genre, tmdb: q.id, titre: f.titre, nom: v.nom || f.original || f.titre, jour: j, revu: false, journal: !!v.vu, deja: deja ? {[film ? "film" : "serie"]: deja} : {}};
  const o = occupe.has("noter:" + cle) ? "disabled" : "";
  const fermer = `<button class="bouton" id="noter-ici" data-noter-ici="${cle}">${T`Fermer`}</button>`;
  return `<article class="anoter">${etoiles(x, film ? "film" : "serie", T`Ta note pour ${f.titre}`)}${carnets[v.vers].fiche ? carnets[v.vers].fiche(x, fermer, o) : `<p class="doux petit">${film ? T("Seule la note part dans Refract.") : T("La note de toute la série part dans Refract, sans toucher à tes épisodes vus.")}</p>
      <div class="actions"><button class="bouton plein" id="seul-${q.id}" data-noter-seul="${cle}" ${o}>${o ? T("Envoi") : T("Noter dans Refract")}</button></div><div class="actions">${fermer}</div>`}</article>`;
}
async function noterSeul(cle) {
  const x = anciens[cle], k = "noter:" + cle, note = saisieDe(x).note[x.genre === "movie" ? "film" : "serie"] || 0;
  if (occupe.has(k)) return;
  if (!note) return dire(T("Choisis d'abord une note."));
  occupe.add(k); dessiner();
  try { recevoir(await api("noter", {cle, quoi: "note", note})); if (N[cle]?.noter) N[cle].noter.note = note; noterIci = null; dire(T`« ${x.titre} » : ${noteDite(note)} dans Refract`); }
  catch (y) { if (y.connexion) { occupe.delete(k); return entrer(); } dire(y.dit ? y.message : T("Ce n'est pas passé, réessaie.")); }
  occupe.delete(k); if ($(".onglets")) dessiner();
}
// sur la page d'accueil
const rappelNoter = () => { const l = aFaire();
  return l.length ? `<section class="regler">${h2(T("À noter"))}${lignes(l.slice(0, 3).map(x => `<li><a class="ligne" href="#noter">${x.affiche ? `<img src="https://image.tmdb.org/t/p/w185${e(x.affiche)}" alt="" loading="lazy">` : `<span class="sans"></span>`}<span class="m"><span class="t">${e(x.titre)}</span><span class="doux petit r">${vuLe(x)}${x.episodes ? `, ${pluriel(x.episodes.length, "épisode")}` : ""}</span></span><span class="d">${x.ouvert ? T("À vérifier") : T("Noter")}</span></a></li>`))}${l.length > 3 ? `<a class="bouton" href="#noter">${T`Voir les ${l.length} titres`}</a>` : ""}</section>` : ""; };

// ---------- comptes reliés, dans le profil
let relier = null;
function vueComptes() {
  const c = D.moi?.suivi;
  if (!c) return "";
  const forme = (quoi, label, aide, attributs) => `<form class="saisies" data-relier="${quoi}" data-saisie><label>${label}<input name="valeur" ${attributs} autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false" required></label>${aide}<button class="bouton plein">${T`Relier`}</button><p class="souci" role="alert"></p></form>`;
  const compte = ([quoi, k]) => { const etat = k.etat(c), ouvert = relier === quoi;
    return `<li><div class="ligne"><span class="m"><span class="t">${k.nom}</span><span class="doux petit r">${e(etat || k.pour(c))}</span></span><button class="bouton court" id="relier-${quoi}" ${etat ? `data-delier="${quoi}"` : k.direct ? `data-direct="${quoi}"` : `data-ouvrir="${quoi}" aria-expanded="${ouvert}"`}>${etat ? T("Retirer") : ouvert ? T("Fermer") : T("Relier")}</button></div>${!etat && ouvert ? forme(quoi, k.label, `<p class="doux petit">${k.aide()}</p>`, k.attributs) : ""}</li>`; };
  return `<section class="etroit serre" id="comptes">${h2(T("Films et séries vus"))}<p class="doux">${T`Quand tu finis un film ou un épisode, Pantouflarr te propose de l'enregistrer et de le noter.`}</p>${lignes(mesCarnets().map(compte))}${
    estRelie() ? `<button class="ligne choisir" id="rappel" aria-pressed="${c.rappel}"><span class="m">${T`Me prévenir à la fin`}<span class="doux petit r">${T`Sur les appareils où les notifications sont activées`}</span></span><span class="case" aria-hidden="true">${c.rappel ? svg('<path d="M5 12l5 5 9-10"/>', 18) : ""}</span></button>` : ""}</section>`;
}
const recevoir = d => { D.moi.suivi = d.suivi; if (d.noter !== undefined) D.noter = d.noter; };
async function relierCompte(corps, ok) {
  try { recevoir(await api("relier", corps)); if (ok) dire(ok); dessiner(); }
  catch (x) { if (x.connexion) return entrer(); dire(x.dit ? x.message : T("Ce n'est pas passé, réessaie.")); }
}

let doigt = null; // {i, depart, bouge}
const viser = ev => {
  const r = doigt.i.parentElement.getBoundingClientRect(), v = Math.max(0, Math.min(10, Math.ceil((ev.clientX - r.left) / r.width * 10)));
  if (v !== +doigt.i.value) { doigt.bouge = true; doigt.i.value = v; doigt.i.dispatchEvent(new Event("input", {bubbles: true})); }
};
page.addEventListener("pointerdown", ev => {
  const z = ev.target.closest(".etoiles");
  if (!z || ev.button) return;
  z.setPointerCapture(ev.pointerId);
  const i = z.querySelector("input");
  doigt = {i, x: ev.clientX, y: ev.clientY, avant: +i.value, bouge: false};
});
page.addEventListener("pointermove", ev => { if (doigt && (doigt.glisse ||= Math.abs(ev.clientX - doigt.x) > 6)) viser(ev); });
page.addEventListener("pointerup", ev => {
  if (!doigt) return;
  viser(ev);
  if (!doigt.bouge && doigt.avant) { doigt.i.value = 0; doigt.i.dispatchEvent(new Event("input", {bubbles: true})); } // retoucher la même note l'enlève
  doigt = null;
});
page.addEventListener("pointercancel", () => { doigt = null; }); // le doigt faisait défiler la page
page.addEventListener("input", ev => {
  const i = ev.target;
  if (!i.dataset.etoiles) return;
  const x = aNoter(i.dataset.etoiles);
  saisieDe(x).note[i.dataset.quoi] = +i.value;
  i.previousElementSibling.style.width = i.value * 10 + "%"; i.previousElementSibling.dataset.l = i.value * 10;
  i.setAttribute("aria-valuetext", noteDite(+i.value));
  carnets[x.vers]?.saisi?.(x);
});
page.addEventListener("submit", async ev => {
  const f = ev.target, quoi = f.dataset.relier;
  if (!quoi) return;
  ev.preventDefault();
  const b = f.querySelector("button"), m = f.querySelector("[role=alert]");
  b.disabled = true; b.textContent = T("Vérification"); m.textContent = "";
  try {
    recevoir(await api("relier", {quoi, valeur: f.valeur.value}));
    f.reset(); document.activeElement?.blur(); relier = null;
    dire(T`${carnets[quoi].nom} relié`); dessiner(); charger();
  } catch (x) { if (x.connexion) return entrer(); m.textContent = x.dit ? x.message : T("Le serveur ne répond pas, réessaie."); b.disabled = false; b.textContent = T("Relier"); }
});
page.addEventListener("click", async ev => {
  const a = ev.target.closest("[data-lettre]");
  if (a) { // le lien ouvre l'appli ; au retour, la page propose de dire que c'est fait
    const x = aNoter(a.dataset.lettre);
    if (x.fiche) return;
    fetch("api/noter", {method: "POST", keepalive: true, headers: {"Content-Type": "application/json"}, body: JSON.stringify({cle: x.cle, quoi: "ouvert"})}).catch(() => {});
    return setTimeout(() => { x.ouvert = true; dessiner(); }, 600);
  }
  const b = ev.target.closest("button");
  if (!b) return;
  if (b.dataset.ouvrir) { document.querySelector("[data-relier]")?.reset(); document.activeElement?.blur(); relier = relier === b.dataset.ouvrir ? null : b.dataset.ouvrir; dessiner(); return $("[data-relier] input")?.focus(); }
  if (b.dataset.direct) return relierCompte({quoi: b.dataset.direct, valeur: "oui"}, T`${carnets[b.dataset.direct].nom} relié`);
  if (b.dataset.delier) { const k = carnets[b.dataset.delier]; return confirm(k.question) && relierCompte({quoi: b.dataset.delier, valeur: ""}, T`${k.nom} retiré`); }
  if (b.id === "rappel") return relierCompte({quoi: "rappel", on: !D.moi.suivi.rappel});
  if (b.dataset.noterIci) { const k = b.dataset.noterIci; noterIci = noterIci === k ? null : k; return dessiner(); }
  if (b.dataset.noterSeul) return noterSeul(b.dataset.noterSeul);
  if (b.dataset.saisir) { const s = saisieDe(aNoter(b.dataset.cle)); s[b.dataset.saisir] = !s[b.dataset.saisir]; return dessiner(); }
  if (!b.dataset.noter) return;
  const quoi = b.dataset.noter, cle = b.dataset.cle, k = "noter:" + cle, x = D.noter.find(y => y.cle === cle);
  if (occupe.has(k)) return;
  occupe.add(k); dessiner();
  try { recevoir(await api("noter", {cle, quoi, ...(quoi === "refract" ? {notes: saisieDe(x).note} : {})})); if (quoi === "refract") dire(T`« ${x.titre} » enregistré dans Refract`); }
  catch (y) { if (y.connexion) { occupe.delete(k); return entrer(); } dire(y.dit ? y.message : T("Ce n'est pas passé, réessaie.")); charger(); }
  occupe.delete(k); if ($(".onglets")) dessiner();
});
