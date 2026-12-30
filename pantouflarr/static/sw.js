"use strict";
// Notifications only: no page is kept in memory here.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", ev => ev.waitUntil(clients.claim()));
self.addEventListener("push", ev => {
  let d = {};
  try { d = ev.data.json(); } catch {}
  ev.waitUntil(registration.showNotification(d.title || "Pantouflarr", {body: d.text || "", tag: d.topic || "pantouflarr", icon: "icon.png", data: d.link}));
});
self.addEventListener("notificationclick", ev => {
  ev.notification.close();
  const n = String(ev.notification.data || ""), link = /^#[a-z]+(\/[a-z0-9]+)*$/.test(n) ? n : "";
  ev.waitUntil((async () => {
    const l = await clients.matchAll({type: "window", includeUncontrolled: true}), c = l.find(x => x.url.startsWith(registration.scope));
    if (!c) return clients.openWindow("./" + link);
    await c.focus(); c.postMessage(link || "#home");
  })());
});
