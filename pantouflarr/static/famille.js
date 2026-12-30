"use strict";
// Le profil (bouton en haut à droite), l'onglet Famille et l'inscription par invitation. Partage les outils de app.js.
const estAdmin = () => D.moi?.admin === true;
const mesOnglets = () => Object.keys(ONGLETS).filter(k => k === "famille" ? estAdmin() : greffeOnglet(k) ? greffeOnglet(k).si?.() ?? true : k !== "transferts" || estAdmin() && D.modules?.transferts);
const estDetail = o => ["fiche", "livre", "profil", "noter"].includes(o);
const boutonProfil = () => D.moi ? `<a class="profil" href="#profil" aria-label="${T`Ton profil et tes réglages`}">${e([...D.moi.nom][0].toUpperCase())}</a>` : "";
const boutonRetour = () => `<button class="retour verre" data-retour>${svg('<path d="M15 5l-7 7 7 7"/>')}<span>${T`Retour`}</span></button>`;

// ---------- profil
let mdpOuvert = false;
function vueProfil() {
  const m = D.moi;
  if (!m) return `${boutonRetour()}<header><h1>${T`Profil`}</h1><p class="doux">${T`Chargement`}</p></header>`;
  const mdp = m.admin ? "" : `<section class="etroit">${h2(T("Mot de passe"))}${mdpOuvert ? `<form class="saisies" id="changer-mdp" data-saisie><input type="text" name="nom" value="${e(m.nom)}" autocomplete="username" hidden>
    <label>${T`Mot de passe actuel`}<input name="actuel" type="password" autocomplete="current-password" required></label>
    <label>${T`Nouveau mot de passe`}<input name="nouveau" type="password" autocomplete="new-password" minlength="8" required></label>
    <p class="doux petit">${T`8 caractères au moins. Tu devras le retaper dans Jellyfin et dans tes applis de télé.`}</p>
    <button class="bouton plein">${T`Changer`}</button><p class="souci" role="alert"></p></form>` : `<button class="bouton" id="ouvrir-mdp">${T`Changer mon mot de passe`}</button>`}</section>`;
  return `${boutonRetour()}<header><h1>${e(m.nom)}</h1><p class="doux">${m.admin ? T("Administrateur") : T("Les mêmes identifiants que dans Jellyfin")}</p></header>${vueComptes()}${vueKindle()}${vueNotifs()}${vueThemes()}${greffes("profil")}${mdp}<p class="doux petit etroit">${T`Titres et images fournis par TMDB${D.modules?.livres ? T(", livres par Apple Books") : ""}. Pantouflarr utilise l'API de TMDB sans être approuvé ni certifié par TMDB.`}</p><button class="pied" data-sortir>${T`Se déconnecter`}</button>`;
}

// famille
let autoInvite = true;
const codeLisible = c => c.replace(/(.{4})(?=.)/g, "$1-");
const lienInvitation = c => `${location.origin}${location.pathname}#invitation/${codeLisible(c)}`;
const jours = fin => { const n = Math.ceil((fin - Date.now() / 1000) / 86400); return n > 1 ? T`Valable encore ${n} jours` : T("Dernier jour"); };
function vueFamille() {
  const f = D.famille;
  const titre = D.modules?.place ? "" : `<header><h1>${T`Famille`}</h1>${f ? `<p class="doux">${pluriel(f.membres.length, "compte")}</p>` : ""}</header>`;
  if (!f) return `${titre}<p class="doux">${f === null ? T("Jellyfin ne répond pas pour l'instant.") : T("Chargement")}</p>`;
  const o = occupe.has("famille") ? "disabled" : "";
  const invitations = f.invitations.map(i => `<li><div class="ligne"><span class="m"><span class="t code">${codeLisible(i.code)}</span><span class="doux petit r">${jours(i.fin)}${i.auto ? "" : T(", demandes à approuver")}</span></span></div><div class="choix suite"><button class="bouton" data-partager="${i.code}">${T`Envoyer`}</button><button class="bouton" data-annuler="${i.code}" ${o}>${T`Annuler`}</button></div></li>`);
  const membres = f.membres.map(m => { const cle = "membre:" + m.id, ouvert = deplies.has(cle), sous = m.admin ? T("Administrateur") : [m.desactive ? T("Désactivé") : m.vu ? T`Connecté ${jour(m.vu)}` : T("Jamais connecté"), !m.seerr ? T("pas relié aux demandes") : m.auto ? "" : T("demandes à approuver"), ...(m.dit || [])].filter(Boolean).join(", ");
    const texte = `<span class="t">${e(m.nom)}${m.admin ? "" : svg(ouvert ? '<path d="M6 15l6-6 6 6"/>' : '<path d="M6 9l6 6 6-6"/>', 14)}</span><span class="doux petit r">${e(sous)}</span>`;
    const b = (quoi, t, plus = "") => `<button class="bouton" id="${quoi}-${e(m.id)}" data-membre="${e(m.id)}" data-faire="${quoi}" ${plus} ${o}>${t}</button>`;
    return `<li><div class="ligne">${m.admin ? `<span class="m">${texte}</span>` : `<button class="m deplier" data-deplier="${e(cle)}" aria-expanded="${ouvert}">${texte}</button>`}</div>${ouvert && !m.admin ? `<div class="choix suite">${
      b("auto", m.auto ? T("Approuver ses demandes moi-même") : T("Accepter ses demandes d'office"), `data-on="${m.auto ? "" : 1}"`)}${b("mdp", T("Nouveau mot de passe"))}${(m.plus || []).map(x => x.lien ? `<a class="bouton" href="${e(x.lien)}">${e(x.texte)}</a>` : b(x.quoi, e(x.texte), `data-on="${x.on ? 1 : ""}"`)).join("")}${b("supprimer", T("Supprimer le compte"))}</div>` : ""}</li>`; });
  return `${titre}<section class="etroit serre">${h2(T("Inviter"))}<p class="doux">${T`Le code sert une fois, pendant 7 jours. La personne choisit son prénom et son mot de passe, et ses comptes ${enListe(f.comptes)} sont créés.`}</p>
    <button class="ligne choisir" id="auto-invite" aria-pressed="${autoInvite}"><span class="m">${T`Accepter ses demandes d'office`}</span><span class="case" aria-hidden="true">${autoInvite ? svg('<path d="M5 12l5 5 9-10"/>', 18) : ""}</span></button>
    <button class="bouton plein" id="inviter" ${o}>${T`Créer une invitation`}</button>${invitations.length ? lignes(invitations) : ""}</section>
    <section class="etroit serre">${h2(T("Membres"))}${f.muet ? panne("Seerr") : ""}${lignes(membres)}<button class="bouton" id="creer" ${o}>${T`Créer un compte moi-même`}</button></section>${greffes("famille")}`;
}
async function agirFamille(corps, ok) {
  if (occupe.has("famille")) return;
  occupe.add("famille"); dessiner();
  try { const d = await api("famille", corps); if (d.famille) D.famille = d.famille; if (ok) dire(ok); return d; }
  catch (x) { if (x.connexion) { occupe.delete("famille"); entrer(); return; } dire(x.dit ? x.message : T("Ce n'est pas passé, réessaie.")); }
  finally { occupe.delete("famille"); if ($(".onglets")) dessiner(); }
}
async function partager(code) {
  const url = lienInvitation(code), text = T`Voici ton invitation pour regarder et demander des films${D.modules?.livres ? T(", des séries et des livres") : T(" et des séries")}. Code : ${codeLisible(code)}`;
  if (navigator.share) try { return await navigator.share({text, url}); } catch (x) { if (x.name === "AbortError") return; }
  try { await navigator.clipboard.writeText(`${text}\n${url}`); dire(T("Invitation copiée")); } catch { prompt(T("Copie ce lien :"), url); }
}
// facile à dicter : trois morceaux sans lettre ambiguë
const motDePasse = () => { const a = "abcdefghjkmnpqrstuvwxyz23456789", r = crypto.getRandomValues(new Uint32Array(12)); return [...r].map(n => a[n % a.length]).join("").replace(/(.{4})(?=.)/g, "$1-"); };
async function agirMembre(b) {
  const m = D.famille.membres.find(x => x.id === b.dataset.membre), quoi = b.dataset.faire, on = !!b.dataset.on;
  if (!m) return;
  if (quoi === "mdp") {
    const mdp = prompt(T`Nouveau mot de passe de ${m.nom}, à noter avant de valider. Ses appareils devront se reconnecter.`, motDePasse());
    return mdp && agirFamille({quoi, id: m.id, mdp}, T`Mot de passe de ${m.nom} changé`);
  }
  const plus = (m.plus || []).find(x => x.quoi === quoi);
  if (plus) return (!plus.question || confirm(plus.question)) && agirFamille({quoi, id: m.id, on}, plus.fait);
  if (quoi === "supprimer" && !confirm(T`Supprimer le compte de ${m.nom} ?\n\nSes comptes ${enListe(D.famille.comptes)} disparaissent, avec ses demandes et tout ce que ce compte a regardé.`)) return;
  return agirFamille({quoi, id: m.id, on}, {auto: on ? T`Les demandes de ${m.nom} partent toutes seules` : T`Les demandes de ${m.nom} attendront ton accord`, supprimer: T`Compte de ${m.nom} supprimé`}[quoi]);
}

// ---------- inscription
const codeInvite = () => location.hash.match(/^#invitation(?:\/([\w-]*))?$/);
function inscrire() {
  page.innerHTML = `<main><form class="porte"><header><h1>${T`Bienvenue`}</h1><p class="doux">${T`Crée ton compte pour regarder et demander des films et des séries.`}</p></header>
    <label>${T`Code d'invitation`}<input name="code" autocomplete="off" autocapitalize="characters" autocorrect="off" spellcheck="false" value="${e(codeInvite()?.[1] || "")}" required></label>
    <label>${T`Prénom`}<input name="nom" autocomplete="username" autocorrect="off" spellcheck="false" maxlength="32" required></label>
    <label>${T`Mot de passe`}<input name="mdp" type="password" autocomplete="new-password" minlength="8" required></label>
    <p class="doux petit">${T`8 caractères au moins. Ton prénom et ce mot de passe serviront aussi dans Jellyfin.`}</p>
    <button class="bouton plein">${T`Créer mon compte`}</button><p class="souci" role="alert"></p><a class="lien" href="#accueil">${T`J'ai déjà un compte`}</a></form></main>`;
  const f = $("form.porte"), m = f.querySelector("[role=alert]"), b = f.querySelector("button");
  if (f.code.value) api("invitation", {code: f.code.value}).then(() => f.nom.focus(), x => { m.textContent = x.dit ? x.message : ""; });
  f.onsubmit = async ev => {
    ev.preventDefault();
    b.disabled = true; b.textContent = T("Création du compte"); m.textContent = "";
    try { await api("inscription", {code: f.code.value, nom: f.nom.value, mdp: f.mdp.value}); history.replaceState(null, "", "#accueil"); venu = "accueil"; entre(); dire(T("Ton compte est prêt")); }
    catch (x) { m.textContent = x.dit ? x.message : T("Le serveur ne répond pas, réessaie."); b.disabled = false; b.textContent = T("Créer mon compte"); }
  };
}

page.addEventListener("submit", async ev => {
  if (ev.target.id !== "changer-mdp") return;
  ev.preventDefault();
  const f = ev.target, b = f.querySelector("button"), m = f.querySelector("[role=alert]");
  b.disabled = true; m.textContent = "";
  try { await api("mdp", {actuel: f.actuel.value, nouveau: f.nouveau.value}); f.reset(); document.activeElement?.blur(); mdpOuvert = false; dire(T("Mot de passe changé")); dessiner(); }
  catch (x) { if (x.connexion) return entrer(); m.textContent = x.dit ? x.message : T("Le serveur ne répond pas, réessaie."); b.disabled = false; }
});
page.addEventListener("click", ev => {
  const b = ev.target.closest("button");
  if (!b) return;
  if (b.id === "ouvrir-mdp") { mdpOuvert = true; dessiner(); return $("#changer-mdp [name=actuel]").focus(); }
  if (b.id === "auto-invite") { autoInvite = !autoInvite; return dessiner(); }
  if (b.id === "inviter") return agirFamille({quoi: "inviter", auto: autoInvite}).then(d => d?.code && dire(T("Invitation créée, touche Envoyer")));
  if (b.dataset.partager) return partager(b.dataset.partager);
  if (b.dataset.annuler) return agirFamille({quoi: "annuler", code: b.dataset.annuler}, T("Invitation annulée"));
  if (b.dataset.faire) return agirMembre(b);
  if (b.id === "creer") {
    const nom = prompt(T("Prénom du nouveau membre"))?.trim(); if (!nom) return;
    const mdp = prompt(T`Mot de passe de ${nom}, à noter avant de valider`, motDePasse());
    return mdp && agirFamille({quoi: "creer", nom, mdp}).then(d => d && dire(d.manque || T`Compte de ${nom} créé`));
  }
});
