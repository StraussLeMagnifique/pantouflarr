"use strict";
// Notifications seulement : aucune page n'est gardée en mémoire ici.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", ev => ev.waitUntil(clients.claim()));
self.addEventListener("push", ev => {
  let d = {};
  try { d = ev.data.json(); } catch {}
  ev.waitUntil(registration.showNotification(d.titre || "Pantouflarr", {body: d.texte || "", tag: d.sujet || "pantouflarr", icon: "icone.png", data: d.lien}));
});
self.addEventListener("notificationclick", ev => {
  ev.notification.close();
  const n = String(ev.notification.data || ""), lien = /^#[a-z]+(\/[a-z0-9]+)*$/.test(n) ? n : "";
  ev.waitUntil((async () => {
    const l = await clients.matchAll({type: "window", includeUncontrolled: true}), c = l.find(x => x.url.startsWith(registration.scope));
    if (!c) return clients.openWindow("./" + lien);
    await c.focus(); c.postMessage(lien || "#accueil");
  })());
});
