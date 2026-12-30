"use strict";
// Notifications on this device. On iPhone, only from the home screen icon, and after a tap.
const notifications = {possible: "serviceWorker" in navigator && "PushManager" in window && "Notification" in window, key: null, ab: null, ready: false, pending: false, requests: null};
const toBytes = s => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));

async function prepareNotifications() {
  if (!notifications.possible) return;
  try {
    const r = await navigator.serviceWorker.register("sw.js");
    notifications.ab = await r.pushManager.getSubscription().catch(() => null);
    notifications.key = (await api("notifications")).key; // read in advance: iOS wants the permission right after the tap
    // after signing in again, the subscription must follow the current session
    if (notifications.ab && Notification.permission === "granted") notifications.requests = (await api("notifications", {subscription: notifications.ab.toJSON()})).requests;
    notifications.ready = true;
  } catch (x) { if (x.login) return; notifications.error = true; }
  if (tab() === "profile" && $(".tabs")) draw();
}
function notificationsView() {
  const iphone = /iPhone|iPad/.test(navigator.userAgent), h = `<section class="narrow">${h2(T("Notifications"))}`, p = t => `<p class="soft">${t}</p>`;
  if (!notifications.possible) return h + p(iphone ? T("First add Pantouflarr to your home screen, then open it from its icon.") : T("This browser cannot receive them.")) + "</section>";
  if (Notification.permission === "denied") return h + p(iphone ? T("They are blocked on this iPhone. To allow them: Settings, Notifications, Pantouflarr.") : T("They are blocked in this browser's settings.")) + "</section>";
  const o = notifications.pending || !notifications.ready ? "disabled" : "";
  if (notifications.ab && Notification.permission === "granted") return h + p(T("Turned on for this device.")) + (notifications.requests ? `<p id="notifications-requests">${T`When a request arrives`}</p><div class="segmented sliding n${isAdmin() ? 3 : 2}" role="group" aria-labelledby="notifications-requests">${(isAdmin() ? [["mine", T("Mine")], ["all", T("All")], ["none", T("None")]] : [["mine", T("Tell me")], ["none", T("Stay quiet")]]).map(([k, t]) => `<button id="requests-${k}" data-notifications="${k}" aria-pressed="${k === notifications.requests}">${t}</button>`).join("")}</div>` : "") + `<div class="actions"><button class="button" data-notifications="trial" ${o}>${T`Send a test`}</button><button class="button" data-notifications="no" ${o}>${T`Turn off`}</button></div></section>`;
  return h + p(notifications.error ? T("The server is not responding, reopen the page to turn them on.") : isAdmin() ? D.modules?.fixes ? T("To know when a request arrives, or when something breaks.") : T("To know when a request arrives.") : T("To know when something you requested is here.")) + `<button class="button full" data-notifications="yes" ${o}>${T`Turn on notifications`}</button></section>`;
}
async function setNotifications(what) {
  if (notifications.pending) return;
  notifications.pending = true;
  if (["mine", "all", "none"].includes(what)) {
    const before = notifications.requests;
    notifications.requests = what; draw();
    try { notifications.requests = (await api("notifications", {subscription: notifications.ab.toJSON(), requests: what})).requests; }
    catch (x) { notifications.requests = before; if (x.login) { notifications.pending = false; return signIn(); } tell(x.said ? x.message : T("Your choice was not saved, try again.")); }
    notifications.pending = false; return draw();
  }
  try {
    if (what === "yes") {
      if (await Notification.requestPermission() !== "granted") return tell(T("Notifications were not allowed."));
      notifications.ab = await (await navigator.serviceWorker.ready).pushManager.subscribe({userVisibleOnly: true, applicationServerKey: toBytes(notifications.key)});
    }
    if (what === "no") {
      await api("notifications", {stop: notifications.ab.endpoint});
      await notifications.ab.unsubscribe(); notifications.ab = null;
      tell(T("Notifications turned off on this device"));
    } else {
      notifications.requests = (await api("notifications", {subscription: notifications.ab.toJSON(), trial: true})).requests;
      tell(T("Test sent, it arrives in a few seconds"));
    }
  } catch (x) {
    if (x.login) return signIn();
    tell(x.said ? x.message : T("Turning them on did not work, try again."));
  } finally { notifications.pending = false; if ($(".tabs")) draw(); }
}
if (notifications.possible) navigator.serviceWorker.addEventListener("message", ev => { location.hash = typeof ev.data === "string" && ev.data[0] === "#" ? ev.data : "home"; load(true); });
