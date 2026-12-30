"use strict";
// La fiche et les actions d'un livre. Partage les outils de app.js, chargé juste après.
const leLivre = () => { const m = location.hash.match(/^#livre\/(b|i)\/([a-z]?\d+)$/); return m && {q: `${m[1]}=${m[2]}`, [m[1]]: m[2], cle: `livre/${m[2]}`}; };
const L = {}, A = {}, langueDe = {}, avisOuverts = new Set();
let sonAuto = false;
try { sonAuto = localStorage.livreAuto === "1"; } catch {}
const EN_ROUTE = ["recherche", "telechargement", "import"];
const enRoute = () => !!D.livres?.demandes.some(d => EN_ROUTE.includes(d.brut));
const maLiseuse = l => ({kindle: T("ma Kindle"), kobo: T("ma Kobo")})[l] || "";
const couverture = b => b.img ? `<img src="${e(b.img)}" alt="" loading="lazy">` : `<span class="vide"></span>`;
const carteLivre = (b, plus) => `<a class="affiche" href="${e(b.lien)}">${couverture(b)}<span class="t">${e(b.t)}</span><span class="${plus ? "ok" : "doux"}">${e(plus || b.a)}</span></a>`;
const railLivres = l => `<div class="rail">${l.map(b => carteLivre(b)).join("")}</div>`;
const derniersLivres = () => bloc(T("Derniers livres"), D.livres, T("La bibliothèque"), d => d.livres.length ? railLivres(d.livres) : `<p class="doux">${T`Aucun livre pour l'instant.`}</p>`);
const bouton = (id, texte, donnees, plein) => { const o = occupe.has(id); return `<button class="bouton ${plein ? "plein" : ""}" id="${id}" ${donnees} ${o ? "disabled" : ""}>${o ? T("Envoi") : texte}</button>`; };

const demandeLivre = x => `<li><a class="ligne" href="${e(x.lien)}">${x.affiche ? `<img src="${e(x.affiche)}" alt="" loading="lazy">` : `<span class="sans"></span>`}<span class="m"><span class="t">${e(x.titre)}</span><span class="doux petit">${e([T("Livre"), estAdmin() && x.qui, enAutreLangue(x.en), jour(x.quand)].filter(Boolean).join(", "))}</span></span>${x.genre === "attente" ? "" : `<span class="d ${x.genre === "neutre" ? "" : x.genre}">${e(x.etat)}</span>`}</a>${
  x.genre === "attente" ? `<div class="choix">${bouton(`oui-${x.id}`, T("Accepter"), `data-dl="${x.id}" data-quoi="accepter"`, true)}${bouton(`non-${x.id}`, T("Refuser"), `data-dl="${x.id}" data-quoi="refuser"`)}</div>` : ""}</li>`;
function vueLivre() {
  const q = leLivre(), f = L[q.cle], a = A[q.cle];
  const retour = boutonRetour(), chef = estAdmin();
  if (!f || f.erreur) return `${retour}<header><h1>${f ? T("Fiche indisponible") : T("Chargement")}</h1>${f ? `<p class="doux">${e(f.erreur)}</p>` : ""}</header>`;
  const ma = maLiseuse(f.liseuse), envoyable = (ma || D.modules?.kindle) && f.own && f.f.some(x => x === "EPUB" || (f.liseuse === "kobo" ? x !== "PDF" : x === "PDF")), peut = D.modules?.demandes_livres;
  // la demande ratée de quelqu'un d'autre n'empêche pas de faire la sienne
  const d = f.own || f.demande?.genre === "souci" && !f.demande.numero ? null : f.demande, rate = d?.genre === "souci", langue = langueDe[q.cle] || (f.en ? "en" : "fr");
  let actions = "", options = "";
  if (f.own) actions = (!envoyable ? "" : ma ? bouton("envoyer", f.moi ? T`Renvoyer sur ${ma}` : T`Envoyer sur ${ma}`, "", !f.moi) : `<a class="bouton" href="#profil">${T`Relier ma Kindle`}</a>`) + (f.f.includes("EPUB") ? `<a class="bouton ${envoyable && ma && !f.moi ? "" : "plein"}" ${f.lire ? `href="${e(f.lire)}">${T("Lire ici")}` : `href="epub/${f.id}" download>${T("Ouvrir l'EPUB")}`}</a>` : "");
  else if (d && !rate) actions = d.genre === "attente" ? bouton(`oui-${d.id}`, T("Accepter"), `data-dl="${d.id}" data-quoi="accepter"`, true) + bouton(`non-${d.id}`, T("Refuser"), `data-dl="${d.id}" data-quoi="refuser"`) : `<span class="bouton fixe">${e(d.etat)}</span>`;
  else if (rate) actions = (d.en && LANGUE === "fr" ? bouton(`fr-${d.id}`, T("Le prendre en français"), `data-dl="${d.id}" data-quoi="francais"`, true) : "") + bouton(`re-${d.id}`, T("Réessayer"), `data-dl="${d.id}" data-quoi="reessayer"`, !d.en || LANGUE !== "fr");
  else if (peut) {
    actions = bouton("demander", langue === "en" ? T("Demander en anglais") : T("Demander en français"), "", true);
    options = `<div class="puces" role="group" aria-label="${T`Langue du livre`}">${[["fr", T("Français")], ["en", T("Anglais")]].map(([k, t]) => `<button class="puce" id="langue-${k}" data-langue="${k}" aria-pressed="${k === langue}">${t}</button>`).join("")}</div>` +
      (ma ? `<button class="ligne choisir colonne" id="auto" aria-pressed="${sonAuto}"><span class="m">${T`L'envoyer sur ${ma} dès son arrivée`}</span><span class="case" aria-hidden="true">${sonAuto ? svg('<path d="M5 12l5 5 9-10"/>', 18) : ""}</span></button>` : "");
  }
  // avis
  const lus = a?.avis || [], montres = avisOuverts.has(q.cle) ? lus : lus.slice(0, 3);
  const avis = `<section>${h2(T("Avis des lecteurs"))}${!a ? `<p class="doux">${T`Lecture des avis`}</p>` : a.note ? `<div class="notes"><div><span class="nb">${a.note.toLocaleString(LOCALE, {minimumFractionDigits: 1, maximumFractionDigits: 1})}<small> / 5</small></span><span class="doux petit">${auPluriel(a.nb) ? T`${a.nb.toLocaleString(LOCALE)} notes sur Apple Books` : T`${a.nb} note sur Apple Books`}</span></div></div>` : `<p class="doux">${a.erreur ? T("Les avis ne répondent pas pour l'instant.") : T("Pas encore d'avis sur Apple Books.")}</p>`}${
    montres.map(x => `<article class="avis"><strong>${e(x.t)}</strong><span class="doux petit">${T`${x.n} sur 5`}</span><p>${e(x.d)}</p></article>`).join("")}${lus.length > montres.length ? `<button class="bouton" id="avis">${lus.length - montres.length > 1 ? T`Voir les ${lus.length - montres.length} autres avis` : T("Voir l'autre avis")}</button>` : ""}
    <div class="actions">${f.babelio && LANGUE === "fr" ? `<a class="bouton" href="${e(f.babelio)}">${T`Babelio`}</a>` : ""}<a class="bouton" href="https://www.amazon.${LANGUE === "fr" ? "fr" : "com"}/s?i=digital-text&amp;k=${encodeURIComponent(`${f.t} ${f.a.split(",")[0]}`)}" rel="noreferrer">${T`Kindle sur Amazon`}</a></div></section>`;
  const rang = (qui, sous, fin, genre = "") => `<li><div class="ligne"><span class="m"><span class="t">${e(qui)}</span>${sous ? `<span class="doux petit r">${e(sous)}</span>` : ""}</span><span class="d ${genre}">${e(fin)}</span></div></li>`;
  const recus = f.own && (chef && (D.modules?.kindle || ma) || f.recus.length) ? `<section>${h2(chef ? T("Qui l'a reçu sur sa liseuse") : T("Envoyé sur ta liseuse"))}${f.recus.length ? lignes(f.recus.map(x => rang(x.qui, "", jour(x.quand), "doux"))) : `<p class="doux">${T`Personne pour l'instant.`}</p>`}</section>` : "";
  const demandes = !f.demandes.length && !(chef && peut) ? "" : `<section>${h2(chef ? T("Qui l'a demandé") : T("Ta demande"))}${f.demandes.length ? lignes(f.demandes.map(x => rang(x.qui, majuscule([jour(x.quand), enAutreLangue(x.en), x.msg].filter(Boolean).join(", ")), x.etat, x.genre === "neutre" || x.genre === "attente" ? "" : x.genre))) : `<p class="doux">${T`Aucune demande.`}</p>`}</section>`;
  // le tome d'après
  let suite = "";
  if (f.suite) { const s = f.suite, sd = s.demande && s.demande.brut !== "pret" && !s.item.own ? s.demande : null;
    suite = `<section>${h2(T("La suite"))}<a class="ligne" href="${e(s.item.lien)}">${s.item.img ? `<img src="${e(s.item.img)}" alt="" loading="lazy">` : `<span class="sans"></span>`}<span class="m"><span class="t">${e(s.t)}</span><span class="doux petit">${T`${e(s.nom)}, tome ${s.n}`}</span></span>${s.item.own ? `<span class="d ok">${T`Déjà là`}</span>` : sd ? `<span class="d ${sd.genre === "souci" ? "souci" : ""}">${e(sd.etat)}</span>` : ""}</a>${s.item.own || sd || !peut ? "" : bouton("suite", T`Demander le tome ${s.n}`, "")}</section>`; }
  const info = (k, t) => t ? `<div><dt class="doux">${k}</dt><dd>${e(t)}</dd></div>` : "";
  const infos = `<section>${h2(T("En détail"))}<dl>${info(T("Auteur"), f.a)}${info(T("Cycle"), f.s && f.n ? T`${f.s}, tome ${f.n}` : f.s)}${info(T("Genre"), f.g && T(f.g))}${info(T("Langue"), f.en ? T("Anglais") : T("Français"))}${f.own ? info(T("Fichier"), f.f.join(", ")) + info(T("Ajouté"), jour(f.quand)) : ""}</dl>${f.own && peut ? bouton("autre", f.en ? T("Le demander en français") : T("Le demander en anglais"), "") : ""}</section>`;
  return `${retour}<div class="fiche bouquin"><div class="entete"><div class="qui livre">${f.img ? `<img src="${e(f.img)}" alt="">` : ""}<div><h1>${e(f.t)}</h1><p class="doux">${e(f.a)}<br>${e([f.g && T(f.g), f.own ? enAutreLangue(f.en) : ""].filter(Boolean).join(", "))}</p></div></div></div>
    ${options}<div class="actions">${actions}</div>
    <div class="deux"><div>${recus}${demandes}${suite}${avis}</div><div>${f.d ? `<section class="tot">${h2(T("Résumé"))}<p class="lignees">${e(f.d)}</p></section>` : ""}${infos}</div></div>${f.voisins.items.length ? `<section>${h2(e(f.voisins.titre))}${railLivres(f.voisins.items)}</section>` : ""}</div>`;
}
async function chargerLivre(seul) {
  const q = leLivre();
  if (!q) return;
  const lire = async (quoi, ou) => { try { ou[q.cle] = await api(`${quoi}?${q.q}`); } catch (x) { if (x.connexion) return entrer(); if (!ou[q.cle]) ou[q.cle] = {erreur: x.dit ? x.message : T("Le serveur ne répond pas, réessaie.")}; } if (leLivre()?.cle === q.cle) dessiner(); };
  await Promise.all([lire("livre", L), seul || A[q.cle] && !A[q.cle].erreur ? null : lire("livre/avis", A)]);
}
async function agirLivre(id, action, corps, ok) {
  if (occupe.has(id)) return;
  occupe.add(id); dessiner();
  try { const d = await api("livre/" + action, corps); if (d.livres) D.livres = d.livres; dire(d.attente ? T("Demande envoyée, en attente d'accord") : ok); }
  catch (x) { if (x.connexion) return entrer(); dire(x.dit ? x.message : T("Ce n'est pas passé, réessaie.")); }
  finally { occupe.delete(id); }
  await chargerLivre(true); dessiner(); charger();
}
page.addEventListener("click", ev => {
  const b = ev.target.closest("button");
  if (!b) return;
  const q = leLivre(), f = q && L[q.cle];
  if (b.dataset.dl) {
    const id = +b.dataset.dl, quoi = b.dataset.quoi, x = D.livres?.demandes.find(d => d.id === id), t = x ? T`« ${x.titre} »` : T("Livre");
    if (quoi === "refuser" && !confirm(x ? T`Refuser ${t}, demandé par ${x.qui} ?` : T`Refuser ${t} ?`)) return;
    return agirLivre(b.id, "demande", {id, quoi}, {accepter: T`${t} accepté`, refuser: T`${t} refusé`, reessayer: T`${t} : nouvelle recherche lancée`, francais: T`${t} : recherche en français lancée`}[quoi]);
  }
  if (!f || f.erreur) return;
  const cible = f.own ? {b: String(f.id)} : {i: String(f.id)}, auto = sonAuto && !!maLiseuse(f.liseuse);
  if (b.dataset.langue) { langueDe[q.cle] = b.dataset.langue; return dessiner(); }
  if (b.id === "auto") { sonAuto = !sonAuto; try { localStorage.livreAuto = sonAuto ? "1" : "0"; } catch {} return dessiner(); }
  if (b.id === "avis") { avisOuverts.add(q.cle); return dessiner(); }
  if (b.id === "envoyer") return agirLivre("envoyer", "envoyer", {b: String(f.id)}, f.liseuse === "kobo" ? T`« ${f.t} » t'attend sur ta Kobo` : T`« ${f.t} » est parti vers ta Kindle`);
  if (b.id === "demander") return agirLivre("demander", "demander", {...cible, auto, langue: langueDe[q.cle] || (f.en ? "en" : "fr")}, T`« ${f.t} » demandé, la recherche est lancée`);
  if (b.id === "autre") return agirLivre("autre", "demander", {...cible, auto: false, langue: f.en ? "fr" : "en"}, f.en ? T`« ${f.t} » demandé en français` : T`« ${f.t} » demandé en anglais`);
  if (b.id === "suite") return agirLivre("suite", "demander", {i: String(f.suite.item.id), auto: false, langue: f.suite.en ? "en" : "fr"}, T`« ${f.suite.t} » demandé, la recherche est lancée`);
});

// ---------- l'adresse de la Kindle, dans le profil
let kindleOuvert = false;
function vueKindle() {
  const m = D.moi;
  if (!D.modules?.kindle) return "";
  return `<section class="etroit serre">${h2("Kindle")}${m.kindle ? `<div class="ligne"><span class="m"><span class="t">${e(m.kindle)}</span><span class="doux petit r">${T`Les livres y partent par mail`}</span></span><button class="bouton court" id="oublier-kindle">${T`Retirer`}</button></div>`
    : kindleOuvert ? `<form class="saisies" id="poser-kindle" data-saisie><label>${T`L'adresse de ta Kindle`}<input name="mail" type="email" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false" placeholder="${T("prenom@kindle.com")}" required></label>
      <p class="doux petit">${T`Tu la trouves dans l'appli Kindle ou sur Amazon, dans les réglages d'envoi de documents. Au même endroit, autorise l'expéditeur`} <b>${e(m.expediteur)}</b>${T`, sinon Amazon refuse les livres.`}</p><button class="bouton plein">${T`Enregistrer`}</button><p class="souci" role="alert"></p></form>`
    : `<p class="doux">${T`Pour recevoir les livres directement sur ta liseuse.`}</p><button class="bouton" id="ouvrir-kindle">${T`Relier ma Kindle`}</button>`}</section>`;
}
page.addEventListener("submit", async ev => {
  if (ev.target.id !== "poser-kindle") return;
  ev.preventDefault();
  const f = ev.target, b = f.querySelector("button"), m = f.querySelector("[role=alert]");
  b.disabled = true; m.textContent = "";
  try { D.moi = (await api("kindle", {mail: f.mail.value})).moi; f.reset(); document.activeElement?.blur(); kindleOuvert = false; dire(T("Kindle enregistrée")); dessiner(); }
  catch (x) { if (x.connexion) return entrer(); m.textContent = x.dit ? x.message : T("Le serveur ne répond pas, réessaie."); b.disabled = false; }
});
page.addEventListener("click", async ev => {
  const b = ev.target.closest("button");
  if (b?.id === "ouvrir-kindle") { kindleOuvert = true; dessiner(); return $("#poser-kindle input").focus(); }
  if (b?.id !== "oublier-kindle" || !confirm(T("Retirer l'adresse de ta Kindle ?"))) return;
  try { D.moi = (await api("kindle", {mail: ""})).moi; dire(T("Adresse retirée")); dessiner(); }
  catch (x) { x.connexion ? entrer() : dire(T("Ce n'est pas passé, réessaie.")); }
});
