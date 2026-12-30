"use strict";
// Transferts en direct, état des applis, et de quoi accrocher une extension. Partage les outils de app.js.

// ---------- extensions : etendre({ou: "accueil" | "transferts" | "applis" | "famille" | "profil", vue: () => html})
// un onglet de plus : etendre({onglet: "meteo", nom, icone (tracés SVG), avant: "chercher", vue, blocs: ["meteo/ciel"], si: () => montré ou non, fige: () => ne pas redessiner})
// demande(genre, tmdb) est appelée quand la personne vient de demander un titre
const greffons = [];
const etendre = x => greffons.push(x);
const greffeOnglet = k => greffons.find(x => x.onglet === k);
const rangerOnglets = o => { for (const x of greffons) if (x.onglet) { const l = Object.entries(o), i = l.findIndex(([k]) => k === x.avant); l.splice(i < 0 ? l.length : i, 0, [x.onglet, [x.nom, x.icone]]); o = Object.fromEntries(l); } return o; };
const greffes = ou => greffons.filter(x => x.ou === ou).map(x => { try { return x.vue() || ""; } catch (y) { console.error(y); return ""; } }).join("");

// ---------- transferts
const debit = o => { const [x, u] = o >= 2 ** 20 ? [num(o / 2 ** 20), T("Mo/s")] : [Math.round(o / 1024), T("Ko/s")]; return `${x} ${u}`; };
const reste = s => s < 90 ? T("1 min") : s < 5400 ? T`${Math.round(s / 60)} min` : s < 129600 ? T`${Math.round(s / 3600)} h` : T`${Math.round(s / 86400)} j`;
function vueTransferts() {
  const t = D.transferts, ligne = (titre, dessous, droite, plus = "") => `<li><div class="ligne"><span class="m"><span class="t">${e(titre)}</span>${dessous ? `<span class="doux petit">${dessous}</span>` : ""}${plus}</span>${droite ? `<span class="d doux">${droite}</span>` : ""}</div></li>`;
  const sous = t ? t.connecte ? T`Envoi ${debit(t.envoi)}, réception ${debit(t.reception)}` : T("qBittorrent est déconnecté du réseau") : t === null ? T("qBittorrent ne répond pas pour l'instant.") : T("Chargement");
  return `<header><h1>${T`Transferts`}</h1><p class="doux">${sous}</p></header><div class="etroit colonne">${t ? `<section>${h2(T("En téléchargement"))}${t.descend.length ? lignes(t.descend.map(x => ligne(x.titre, T`${x.pct} % de ${taille(x.taille).join(" ")}, ${x.vitesse ? debit(x.vitesse) : T("en attente")}${x.reste && x.vitesse ? T`, reste ${reste(x.reste)}` : ""}`, "", `<span class="jauge avance" role="img" aria-label="${pourCent(x.pct)}"><i data-l="${x.pct}"></i></span>`))) : `<p class="doux">${T`Rien ne se télécharge.`}</p>`}</section>` : ""}${aRegler("file")}${
    t ? `<section>${h2(T("Partages en cours"))}${t.monte.length ? lignes(t.monte.map(x => ligne(x.titre, "", debit(x.vitesse)))) : `<p class="doux">${T`Rien ne part en ce moment.`}</p>`}</section>${t.finis.length ? `<section>${h2(T("Derniers terminés"))}${lignes(t.finis.map(x => ligne(x.titre, taille(x.taille).join(" "), jour(x.quand))))}</section>` : ""}` : ""}${greffes("transferts")}</div>`;
}

// ---------- l'accueil de l'administrateur : l'état du serveur, deux chiffres, et de quoi ouvrir les applis
const raccourci = nom => (D.liens?.applis || []).find(x => x.nom === nom);
function enteteServeur() {
  const l = D.applis?.liste, casse = (l || []).filter(x => x.etat === "panne"), muets = (D.regler?.liste || []).filter(x => x.cle.startsWith("tracker:"));
  let titre = T("Tout va bien"), sous = "", mal = false;
  if (!l) { titre = D.applis === null ? T("État inconnu") : "Pantouflarr"; mal = D.applis === null; sous = mal ? T("L'état des applis n'est pas lisible pour l'instant") : T("Chargement"); }
  else if (casse.length) { mal = true; titre = casse.length === 1 ? T`${e(casse[0].nom)} en panne` : T`${casse.length} services en panne`; sous = casse.length === 1 ? T`Les ${l.length - 1} autres services marchent` : e(casse.map(x => x.nom).join(", ")); }
  else if (muets.length) { mal = true; titre = muets.length === 1 ? T`${e(muets[0].titre)} en panne` : T`${muets.length} trackers en panne`; sous = T`Les ${l.length} services marchent`; }
  else sous = T`${l.filter(x => x.etat === "ok").length} services sur ${l.length} en marche`;
  return `<header><h1>${titre}</h1><p class="doux"><span class="point ${mal ? "souci" : "ok"}"></span>${sous}</p>${enCeMoment()}</header>`;
}
function chiffres() {
  const d = D.disque, t = D.transferts, carte = (nom, c) => `<div><span class="doux petit">${nom}</span>${c}</div>`, l = [];
  if (d) { const pct = Math.round(d.pris / d.total * 100), [x, u] = taille(Math.max(0, d.total - d.pris)), [y, v] = taille(d.total);
    l.push(carte(T("Place libre"), `<span class="nb">${x} <small>${u === v ? "" : u + " "}${T`sur ${y} ${v}`}</small></span><div class="jauge" role="img" aria-label="${T`${pct} % utilisés`}"><i data-l="${pct}"></i></div>`)); }
  else if (d === null) l.push(carte(T("Place libre"), `<span class="doux">${T`Inconnue`}</span>`));
  if (t) { const [x, u] = debit(t.envoi).split(" ");
    l.push(carte(T("Envoi en cours"), `<span class="nb">${x} <small>${u}</small></span><span class="doux petit">${t.connecte ? t.reception >= 1000 ? T`Réception : ${debit(t.reception)}` : T("Rien en réception") : T("Déconnecté du réseau")}</span>`)); }
  else if (t === null) l.push(carte(T("Envoi en cours"), `<span class="doux">${T`qBittorrent ne répond pas`}</span>`));
  return l.length ? `<div class="chiffres">${l.join("")}</div>` : "";
}
const partages = () => D.transferts?.monte.length ? `<section class="large">${h2(T("Partages en cours"))}${lignes(D.transferts.monte.slice(0, 4).map(x => `<li><div class="ligne"><span class="m t">${e(x.titre)}</span><span class="d doux">${debit(x.vitesse)}</span></div></li>`))}</section>` : "";
const tuile = x => `<a class="appli" href="${e(x.url)}"><span>${x.icone ? `<img src="${e(x.icone)}" alt="">` : `<b aria-hidden="true">${e([...x.nom][0].toUpperCase())}</b>`}</span>${e(x.nom)}${D.applis?.liste.some(y => y.nom === x.nom && y.etat === "panne") ? `<i class="point souci" role="img" aria-label="${T`en panne`}"></i>` : ""}</a>`;
const grille = l => `<div class="grille">${l.map(tuile).join("")}</div>`;
const lanceur = () => D.liens?.applis?.length ? `<section class="large">${h2(T("Applis"))}${grille(D.liens.applis)}</section>` : "";
const raccourcisMembre = () => { const l = [...(D.liens?.applis || []), ...(D.moi?.raccourcis || [])]; return l.length ? `<section>${h2(D.modules?.livres ? T("Regarder et lire") : T("Regarder"))}${grille(l)}</section>` : ""; };

// ---------- applis
function vueApplis() {
  const a = D.applis;
  if (!a) return `<p class="doux">${a === null ? T("L'état des applis n'est pas lisible pour l'instant.") : T("Lecture de l'état des applis")}</p>`;
  const l = [...a.liste].sort((x, y) => (x.etat === "ok") - (y.etat === "ok") || x.nom.localeCompare(y.nom, LANGUE)), mal = l.filter(x => x.etat === "panne");
  const g = {}; for (const x of D.liens?.applis || []) (g[x.groupe] ||= []).push(x);
  return `${Object.entries(g).map(([t, z]) => `<section class="etroit">${h2(e(T(t)))}${grille(z)}</section>`).join("")}<section class="etroit serre">${h2(mal.length ? mal.length === 1 ? T`${e(mal[0].nom)} est en panne` : T`${mal.length} applis en panne` : l.every(x => x.etat === "ok") ? T("Tout marche") : T("Vérification en cours"))}${lignes(l.map(x => `<li><div class="ligne"><span class="m"><span class="t"><i class="point ${x.encours ? "" : x.etat}"></i>${e(x.nom)}</span><span class="petit r ${x.etat === "panne" && !x.encours ? "souci" : "doux"}">${e(x.encours || x.raison || (x.version ? T`En marche, version ${x.version}` : T("En marche")))}</span></span>${
    x.encours ? `<span class="tourne" role="img" aria-label="${T`En cours`}"></span>` : x.question ? `<button class="bouton court" id="relancer-${e(x.nom)}" data-relancer="${e(x.nom)}" aria-label="${T`Relancer ${e(x.nom)}`}">${T`Relancer`}</button>` : ""}</div></li>`))}</section>${greffes("applis")}`;
}
async function relancer(nom) {
  const x = D.applis?.liste.find(y => y.nom === nom);
  if (!x || x.encours || !confirm(x.question)) return;
  x.encours = T("Un instant"); dessiner();
  try { const d = await api("relancer", {nom}); if (d.applis) D.applis = d.applis; }
  catch (y) { if (y.connexion) return entrer(); x.encours = null; dire(y.dit ? y.message : T("Ce n'est pas passé, réessaie.")); }
  dessiner(); charger();
}
page.addEventListener("click", ev => { const b = ev.target.closest("[data-relancer]"); if (b) relancer(b.dataset.relancer); });
