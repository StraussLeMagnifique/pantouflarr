"use strict";
// Notifications sur cet appareil. Sur iPhone, seulement depuis l'icône de l'écran d'accueil, et après un appui.
const notifs = {possible: "serviceWorker" in navigator && "PushManager" in window && "Notification" in window, cle: null, ab: null, pret: false, occupe: false, demandes: null};
const octets = s => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));

async function preparerNotifs() {
  if (!notifs.possible) return;
  try {
    const r = await navigator.serviceWorker.register("sw.js");
    notifs.ab = await r.pushManager.getSubscription().catch(() => null);
    notifs.cle = (await api("notifs")).cle; // lue d'avance : iOS veut l'autorisation dans la foulée de l'appui
    // après une nouvelle connexion, l'abonnement doit suivre la session en cours
    if (notifs.ab && Notification.permission === "granted") notifs.demandes = (await api("notifs", {abonnement: notifs.ab.toJSON()})).demandes;
    notifs.pret = true;
  } catch (x) { if (x.connexion) return; notifs.erreur = true; }
  if (onglet() === "profil" && $(".onglets")) dessiner();
}
function vueNotifs() {
  const iphone = /iPhone|iPad/.test(navigator.userAgent), h = `<section class="etroit">${h2(T("Notifications"))}`, p = t => `<p class="doux">${t}</p>`;
  if (!notifs.possible) return h + p(iphone ? T("Ajoute d'abord Pantouflarr à ton écran d'accueil, puis ouvre-le depuis son icône.") : T("Ce navigateur ne sait pas en recevoir.")) + "</section>";
  if (Notification.permission === "denied") return h + p(iphone ? T("Elles sont refusées sur cet iPhone. Pour les autoriser : Réglages, Notifications, Pantouflarr.") : T("Elles sont refusées dans les réglages de ce navigateur.")) + "</section>";
  const o = notifs.occupe || !notifs.pret ? "disabled" : "";
  if (notifs.ab && Notification.permission === "granted") return h + p(T("Activées sur cet appareil.")) + (notifs.demandes ? `<p id="notifs-demandes">${T`Quand une demande arrive`}</p><div class="choixgenre glisse n${estAdmin() ? 3 : 2}" role="group" aria-labelledby="notifs-demandes">${(estAdmin() ? [["miennes", T("Les miennes")], ["toutes", T("Toutes")], ["aucune", T("Aucune")]] : [["miennes", T("Prévenir")], ["aucune", T("Ne rien dire")]]).map(([k, t]) => `<button id="demandes-${k}" data-notifs="${k}" aria-pressed="${k === notifs.demandes}">${t}</button>`).join("")}</div>` : "") + `<div class="actions"><button class="bouton" data-notifs="essai" ${o}>${T`Envoyer un essai`}</button><button class="bouton" data-notifs="non" ${o}>${T`Désactiver`}</button></div></section>`;
  return h + p(notifs.erreur ? T("Le serveur ne répond pas, rouvre la page pour les activer.") : estAdmin() ? D.modules?.regler ? T("Pour savoir quand une demande arrive, ou quand quelque chose tombe en panne.") : T("Pour savoir quand une demande arrive.") : T("Pour savoir quand ce que tu as demandé est arrivé.")) + `<button class="bouton plein" data-notifs="oui" ${o}>${T`Activer les notifications`}</button></section>`;
}
async function reglerNotifs(quoi) {
  if (notifs.occupe) return;
  notifs.occupe = true;
  if (["miennes", "toutes", "aucune"].includes(quoi)) {
    const avant = notifs.demandes;
    notifs.demandes = quoi; dessiner();
    try { notifs.demandes = (await api("notifs", {abonnement: notifs.ab.toJSON(), demandes: quoi})).demandes; }
    catch (x) { notifs.demandes = avant; if (x.connexion) { notifs.occupe = false; return entrer(); } dire(x.dit ? x.message : T("Le choix n'est pas enregistré, réessaie.")); }
    notifs.occupe = false; return dessiner();
  }
  try {
    if (quoi === "oui") {
      if (await Notification.requestPermission() !== "granted") return dire(T("Les notifications n'ont pas été autorisées."));
      notifs.ab = await (await navigator.serviceWorker.ready).pushManager.subscribe({userVisibleOnly: true, applicationServerKey: octets(notifs.cle)});
    }
    if (quoi === "non") {
      await api("notifs", {arreter: notifs.ab.endpoint});
      await notifs.ab.unsubscribe(); notifs.ab = null;
      dire(T("Notifications désactivées sur cet appareil"));
    } else {
      notifs.demandes = (await api("notifs", {abonnement: notifs.ab.toJSON(), essai: true})).demandes;
      dire(T("Essai envoyé, il arrive dans quelques secondes"));
    }
  } catch (x) {
    if (x.connexion) return entrer();
    dire(x.dit ? x.message : T("L'activation n'a pas marché, réessaie."));
  } finally { notifs.occupe = false; if ($(".onglets")) dessiner(); }
}
if (notifs.possible) navigator.serviceWorker.addEventListener("message", ev => { location.hash = typeof ev.data === "string" && ev.data[0] === "#" ? ev.data : "accueil"; charger(true); });
