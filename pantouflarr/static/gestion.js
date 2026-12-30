"use strict";
// L'onglet Gestion de l'administrateur : la place sur le disque et la famille ; et « À régler », sur l'accueil. Partage les outils de app.js.
const poids = o => taille(o).join(" ");
const VOLETS = [["place", T("Place")], ["famille", T("Famille")], ["applis", T("Applis")]], VUES_VOLET = {applis: () => vueApplis(), place: () => vuePlace(), famille: () => vueFamille()};
let volet = "place";
try { volet = localStorage.volet || volet; } catch {}
const mesVolets = () => VOLETS.filter(([k]) => k === "famille" || D.modules?.[k]);
const leVolet = () => (mesVolets().find(([k]) => k === volet) || mesVolets()[0])[0];
const vueGestion = () => mesVolets().length < 2 ? vueFamille() : `<header><h1>${T`Administration`}</h1></header><div class="etroit"><div class="choixgenre glisse n${mesVolets().length}" role="group" aria-label="${T`Partie`}">${mesVolets().map(([k, t]) => `<button id="volet-${k}" data-volet="${k}" aria-pressed="${k === leVolet()}">${t}</button>`).join("")}</div></div>${VUES_VOLET[leVolet()]()}`;

// place : ce qui peut partir, d'après ce que chacun a regardé
const POUR = {jamais: [T("Jamais regardé"), T("Personne ne les a lancés")], vu: [T("Déjà vu"), T("Terminés par tous ceux qui les ont commencés")], laisse: [T("Laissé en route"), T("Commencés, puis plus rien depuis trois mois")]};
const garde = new Set();
let pour = "jamais", montrer = 20;
const depuisQuand = j => j < 60 ? T`${j} jours` : j < 700 ? T`${Math.round(j / 30.4)} mois` : T`${Math.round(j / 365)} ans`;
const moisDe = d => d.toLocaleDateString(LOCALE, {month: "long", year: "numeric"});
function vuePlace() {
  const p = D.place;
  if (!p) return `<p class="doux">${p === null ? T("Jellyfin, Sonarr, Radarr ou qBittorrent ne répond pas pour l'instant.") : T("Calcul de la place")}</p>`;
  const q = p.disque, pct = q && Math.round(q.pris / q.total * 100), [x, u] = q ? taille(Math.max(0, q.total - q.pris)) : [], [y, v] = q ? taille(q.total) : [];
  const rythme = p.plein ? T`À ce rythme, plein vers ${moisDe(new Date(p.plein + "T12:00:00"))}` : p.etat === "stable" ? T("Il ne se remplit pas en ce moment") : "";
  if (!p.liste.some(t => t.pour === pour)) pour = p.liste[0]?.pour || pour;
  const l = p.liste.filter(t => t.pour === pour), choisis = p.liste.filter(t => garde.has(t.nom));
  const ligne = t => { const on = garde.has(t.nom), qui = t.pour === "laisse" ? t.commence : t.vu;
    const sous = [poids(t.taille), t.saisons > 1 ? T`${t.saisons} saisons` : "", T`là depuis ${depuisQuand(t.age)}`, t.qui ? T`demandé par ${t.qui}` : ""].filter(Boolean).join(", ");
    const vu = [qui.length ? `${t.pour === "laisse" ? T`Commencé par ${enListe(qui)}` : T`Vu par ${enListe(qui)}`}${t.dernier ? `, ${moisDe(new Date(t.dernier * 1000))}` : ""}` : "", t.seul ? T("Tu es le seul à le partager") : ""].filter(Boolean).join(". ");
    return `<li><button class="ligne choisir" data-garde="${e(t.nom)}" aria-pressed="${on}" ${p.encours ? "disabled" : ""}><img src="${e(t.image)}" alt="" loading="lazy"><span class="m"><span class="t">${e(t.titre)}${t.saison !== null ? T`, saison ${t.saison}` : ""}</span><span class="doux petit r">${e(sous)}</span>${vu ? `<span class="doux petit r">${e(vu)}</span>` : ""}</span><span class="case" aria-hidden="true">${on ? svg('<path d="M5 12l5 5 9-10"/>', 18) : ""}</span></button></li>`; };
  return `<section class="etroit serre">${q ? `<p class="nb">${x} ${u} <small>${T`libres sur ${y} ${v}`}</small></p><div class="jauge" role="img" aria-label="${T`${pct} % utilisés`}"><i data-l="${pct}"></i></div>` : `<p class="doux">${T`La taille du disque n'est pas lisible.`}</p>`}${rythme ? `<p class="doux">${rythme}</p>` : ""}<p class="doux petit">${p.parts.map(g => `${e(g.nom)} ${poids(g.taille)}`).join(", ")}</p></section>
    <section class="etroit serre">${h2(T("À libérer"))}<div class="puces" role="group" aria-label="${T`Pourquoi`}">${Object.entries(POUR).map(([k, [t]]) => { const n = p.liste.filter(z => z.pour === k).length; return n ? `<button class="puce" id="pour-${k}" data-pour="${k}" aria-pressed="${k === pour}">${t} (${n})</button>` : ""; }).join("")}</div>
    ${l.length ? `<p class="doux petit">${POUR[pour][1]}${pour === "jamais" && p.depuis ? T` depuis ${moisDe(new Date(p.depuis * 1000))}, début de l'historique de Jellyfin` : ""}${T`. ${poids(l.reduce((s, t) => s + t.taille, 0))} en tout. Les favoris, les séries suivies${p.voulus ? T(", ce que quelqu'un veut voir") : ""}${p.torrents ? T(" et ce qui doit encore être partagé") : ""} n'y sont pas.`}</p>${lignes(l.slice(0, montrer).map(ligne))}${l.length > montrer ? `<button class="bouton" id="plus-place">${T`En voir plus`}</button>` : ""}` : `<p class="doux">${T`Rien à proposer ici.`}</p>`}</section>${
    p.encours ? `<p class="barre verre"><span class="tourne"></span>${e(p.encours)}</p>` : choisis.length ? `<button class="barre verre" id="liberer">${T`Supprimer ${pluriel(choisis.length, "titre")}, ${poids(choisis.reduce((s, t) => s + t.taille, 0))}`}</button>` : ""}`;
}
async function liberer() {
  const l = D.place.liste.filter(t => garde.has(t.nom)), noms = l.slice(0, 6).map(t => "• " + t.titre + (t.saison !== null ? T`, saison ${t.saison}` : "")).join("\n");
  if (!confirm(T`Supprimer définitivement ${pluriel(l.length, "titre")} ?\n\n${noms}${l.length > 6 ? T`\net ${l.length - 6} de plus` : ""}\n\nLeurs fichiers sont effacés${D.place.torrents ? T(" et leur partage s'arrête") : ""}.`)) return;
  try { await api("place", {noms: l.map(t => t.nom)}); garde.clear(); D.place.encours = T("Suppression"); dessiner(); charger(); }
  catch (x) { if (x.connexion) return entrer(); dire(x.dit ? x.message : T("La suppression n'est pas partie, réessaie.")); }
}

// ---------- à régler
let toutRegler = false, reglerA = 0;
const faitsVus = new Set(), arriveeIci = Date.now() / 1000;
const enTravaux = () => !!D.place?.encours || !!D.regler?.liste.some(x => x.encours) || !!D.applis?.liste.some(x => x.encours || x.etat === "attente");
function aRegler(genre) {
  if (D.regler === null && !genre) return `<section class="regler">${h2(T("À régler"))}<p class="doux">${T`La liste n'est pas lisible pour l'instant.`}</p></section>`;
  const l = (D.regler?.liste || []).filter(x => !genre || x.genre === genre), n = genre || toutRegler ? 99 : innerWidth < 900 ? 3 : 5;
  if (!l.length) return "";
  const ligne = x => {
    const [a, ...b] = x.choix[0]?.quoi === "ignorer" ? [null, ...x.choix] : x.choix, ou = x.ouvrir && raccourci(x.ouvrir), plus = (b.length || ou) && !x.encours, ouvert = deplies.has(x.cle);
    const texte = `<span class="t">${e(x.titre)}${plus ? svg(ouvert ? '<path d="M6 15l6-6 6 6"/>' : '<path d="M6 9l6 6 6-6"/>', 14) : ""}</span><span class="petit r ${x.genre === "panne" ? "souci" : "doux"}">${e(x.encours || x.raison)}</span>`;
    const action = (c, cl) => `<button class="bouton ${cl}" id="r-${e(x.cle)}-${e(c.quoi)}" data-regler="${e(x.cle)}" data-quoi="${e(c.quoi)}">${e(c.texte)}</button>`;
    return `<li><div class="ligne">${plus ? `<button class="m deplier" data-deplier="${e(x.cle)}" aria-expanded="${ouvert}">${texte}</button>` : `<span class="m">${texte}</span>`}${x.encours ? `<span class="tourne" role="img" aria-label="${T`En cours`}"></span>` : a ? action(a, "court") : ""}</div>${plus && ouvert ? `<div class="choix suite">${b.map(c => action(c, "")).join("")}${ou ? `<a class="bouton" href="${e(ou.url)}">${T`Ouvrir ${e(ou.nom)}`}</a>` : ""}</div>` : ""}</li>`;
  };
  return `<section class="regler">${h2(T("À régler"))}${lignes(l.slice(0, n).map(ligne))}${l.length > n ? `<button class="bouton" id="tout-regler">${l.length - n > 1 ? T`Voir les ${l.length - n} autres` : T("Voir le dernier")}</button>` : ""}</section>`;
}
function annoncerFaits() {
  for (const f of [...(D.regler?.faits || []), ...(D.place?.faits || []), ...(D.applis?.faits || [])]) if (!faitsVus.has(f.n)) { faitsVus.add(f.n); if (f.quand > arriveeIci) dire(f.texte); }
}
async function regler(cle, quoi) {
  const x = D.regler?.liste.find(y => y.cle === cle), c = x?.choix.find(y => y.quoi === quoi);
  if (!c || x.encours || c.question && !confirm(c.question)) return;
  x.encours = T("Un instant"); reglerA = Date.now(); dessiner();
  try { const d = await api("regler", {cle, quoi}); reglerA = Date.now(); if (d.regler) D.regler = d.regler; }
  catch (y) { if (y.connexion) return entrer(); x.encours = null; dire(y.dit ? y.message : T("Ce n'est pas passé, réessaie.")); }
  dessiner(); charger();
}
page.addEventListener("click", ev => {
  const b = ev.target.closest("button");
  if (!b) return;
  if (b.dataset.regler) return regler(b.dataset.regler, b.dataset.quoi);
  if (b.id === "tout-regler") { toutRegler = true; return dessiner(); }
  if (b.dataset.volet) { volet = b.dataset.volet; try { localStorage.volet = volet; } catch {} dessiner(); return charger(); }
  if (b.dataset.pour) { pour = b.dataset.pour; montrer = 20; return dessiner(); }
  if (b.dataset.garde) { const k = b.dataset.garde; garde.has(k) ? garde.delete(k) : garde.add(k); return dessiner(); }
  if (b.id === "plus-place") { montrer += 40; return dessiner(); }
  if (b.id === "liberer") return liberer();
});
