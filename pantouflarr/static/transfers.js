"use strict";
// Live transfers, state of the apps, and what an extension hooks into. Shares the tools of app.js.

// ---------- extensions: extend({where: "home" | "transfers" | "apps" | "family" | "profile", view: () => html})
// one more tab: extend({tab: "weather", name, icon (SVG paths), before: "search", view, blocks: ["weather/sky"], shown: () => shown or not, frozen: () => do not redraw})
// asked(kind, tmdb) is called when the person has just requested a title
const extensions = [];
const extend = x => extensions.push(x);
const extensionTab = k => extensions.find(x => x.tab === k);
const arrangeTabs = o => { for (const x of extensions) if (x.tab) { const l = Object.entries(o), i = l.findIndex(([k]) => k === x.before); l.splice(i < 0 ? l.length : i, 0, [x.tab, [x.name, x.icon]]); o = Object.fromEntries(l); } return o; };
const extensionsAt = where => extensions.filter(x => x.where === where).map(x => { try { return x.view() || ""; } catch (y) { console.error(y); return ""; } }).join("");

// ---------- transfers
const rate = o => { const [x, u] = o >= 2 ** 20 ? [num(o / 2 ** 20), T("MB/s")] : [Math.round(o / 1024), T("KB/s")]; return `${x} ${u}`; };
const left = s => s < 90 ? T("1 min") : s < 5400 ? T`${Math.round(s / 60)} min` : s < 129600 ? T`${Math.round(s / 3600)} h` : T`${Math.round(s / 86400)} d`;
function transfersView() {
  const t = D.transfers, row = (title, below, right, more = "") => `<li><div class="row"><span class="m"><span class="t">${e(title)}</span>${below ? `<span class="soft small">${below}</span>` : ""}${more}</span>${right ? `<span class="d soft">${right}</span>` : ""}</div></li>`;
  const under = t ? t.connected ? T`Up ${rate(t.upload)}, down ${rate(t.download)}` : T("qBittorrent is disconnected from the network") : t === null ? T("qBittorrent is not responding right now.") : T("Loading");
  return `<header><h1>${T`Transfers`}</h1><p class="soft">${under}</p></header><div class="narrow column">${t ? `<section>${h2(T("Now downloading"))}${t.incoming.length ? rows(t.incoming.map(x => row(x.title, T`${x.pct}% of ${size(x.size).join(" ")}, ${x.speed ? rate(x.speed) : T("waiting")}${x.left && x.speed ? T`, ${left(x.left)} left` : ""}`, "", `<span class="gauge progress" role="img" aria-label="${percent(x.pct)}"><i data-l="${x.pct}"></i></span>`))) : `<p class="soft">${T`Nothing is downloading.`}</p>`}</section>` : ""}${fixesSection("file")}${
    t ? `<section>${h2(T("Sharing now"))}${t.outgoing.length ? rows(t.outgoing.map(x => row(x.title, "", rate(x.speed)))) : `<p class="soft">${T`Nothing is being sent right now.`}</p>`}</section>${t.finished.length ? `<section>${h2(T("Last finished"))}${rows(t.finished.map(x => row(x.title, size(x.size).join(" "), day(x.at))))}</section>` : ""}` : ""}${extensionsAt("transfers")}</div>`;
}

// ---------- the administrator's home: state of the server, two figures, and what opens the apps
const shortcut = name => (D.links?.apps || []).find(x => x.name === name);
function serverHeader() {
  const l = D.apps?.listing, broken = (l || []).filter(x => x.state === "outage"), mute = (D.fixes?.listing || []).filter(x => x.key.startsWith("tracker:"));
  let title = T("All good"), under = "", bad = false;
  if (!l) { title = D.apps === null ? T("Unknown state") : "Pantouflarr"; bad = D.apps === null; under = bad ? T("The state of the apps cannot be read right now") : T("Loading"); }
  else if (broken.length) { bad = true; title = broken.length === 1 ? T`${e(broken[0].name)} is not working` : T`${broken.length} services are down`; under = broken.length === 1 ? T`The other ${l.length - 1} services are running` : e(broken.map(x => x.name).join(", ")); }
  else if (mute.length) { bad = true; title = mute.length === 1 ? T`${e(mute[0].title)} is not working` : T`${mute.length} trackers are down`; under = T`All ${l.length} services are running`; }
  else under = T`${l.filter(x => x.state === "ok").length} of ${l.length} services running`;
  return `<header><h1>${title}</h1><p class="soft"><span class="dot ${bad ? "trouble" : "ok"}"></span>${under}</p>${rightNow()}</header>`;
}
function figures() {
  const d = D.disk, t = D.transfers, card = (name, c) => `<div><span class="soft small">${name}</span>${c}</div>`, l = [];
  if (d) { const pct = Math.round(d.used / d.total * 100), [x, u] = size(Math.max(0, d.total - d.used)), [y, v] = size(d.total);
    l.push(card(T("Free space"), `<span class="nb">${x} <small>${u === v ? "" : u + " "}${T`of ${y} ${v}`}</small></span><div class="gauge" role="img" aria-label="${T`${pct}% used`}"><i data-l="${pct}"></i></div>`)); }
  else if (d === null) l.push(card(T("Free space"), `<span class="soft">${T`Unknown`}</span>`));
  if (t) { const [x, u] = rate(t.upload).split(" ");
    l.push(card(T("Upload now"), `<span class="nb">${x} <small>${u}</small></span><span class="soft small">${t.connected ? t.download >= 1000 ? T`Download: ${rate(t.download)}` : T("Nothing coming in") : T("Disconnected from the network")}</span>`)); }
  else if (t === null) l.push(card(T("Upload now"), `<span class="soft">${T`qBittorrent is not responding`}</span>`));
  return l.length ? `<div class="figures">${l.join("")}</div>` : "";
}
const sharing = () => D.transfers?.outgoing.length ? `<section class="wide">${h2(T("Sharing now"))}${rows(D.transfers.outgoing.slice(0, 4).map(x => `<li><div class="row"><span class="m t">${e(x.title)}</span><span class="d soft">${rate(x.speed)}</span></div></li>`))}</section>` : "";
const tile = x => `<a class="app" href="${e(x.url)}"><span>${x.icon ? `<img src="${e(x.icon)}" alt="">` : `<b aria-hidden="true">${e([...x.name][0].toUpperCase())}</b>`}</span>${e(x.name)}${D.apps?.listing.some(y => y.name === x.name && y.state === "outage") ? `<i class="dot trouble" role="img" aria-label="${T`down`}"></i>` : ""}</a>`;
const grid = l => `<div class="grid">${l.map(tile).join("")}</div>`;
const launcher = () => D.links?.apps?.length ? `<section class="wide">${h2(T("Apps"))}${grid(D.links.apps)}</section>` : "";
const memberShortcuts = () => { const l = [...(D.links?.apps || []), ...(D.me?.shortcuts || [])]; return l.length ? `<section>${h2(D.modules?.books ? T("Watch and read") : T("Watch"))}${grid(l)}</section>` : ""; };

// ---------- apps
function appsView() {
  const a = D.apps;
  if (!a) return `<p class="soft">${a === null ? T("The state of the apps cannot be read right now.") : T("Reading the state of the apps")}</p>`;
  const l = [...a.listing].sort((x, y) => (x.state === "ok") - (y.state === "ok") || x.name.localeCompare(y.name, LANGUAGE)), bad = l.filter(x => x.state === "outage");
  const g = {}; for (const x of D.links?.apps || []) (g[x.group] ||= []).push(x);
  return `${Object.entries(g).map(([t, z]) => `<section class="narrow">${h2(e(T(t)))}${grid(z)}</section>`).join("")}<section class="narrow tight">${h2(bad.length ? bad.length === 1 ? T`${e(bad[0].name)} is down` : T`${bad.length} apps are down` : l.every(x => x.state === "ok") ? T("Everything is running") : T("Checking now"))}${rows(l.map(x => `<li><div class="row"><span class="m"><span class="t"><i class="dot ${x.busy ? "" : x.state}"></i>${e(x.name)}</span><span class="small r ${x.state === "outage" && !x.busy ? "trouble" : "soft"}">${e(x.busy || x.reason || (x.version ? T`Running, version ${x.version}` : T("Running")))}</span></span>${
    x.busy ? `<span class="spinner" role="img" aria-label="${T`Ongoing`}"></span>` : x.question ? `<button class="button short" id="restart-${e(x.name)}" data-restart="${e(x.name)}" aria-label="${T`Restart ${e(x.name)}`}">${T`Restart`}</button>` : ""}</div></li>`))}</section>${extensionsAt("apps")}`;
}
async function restart(name) {
  const x = D.apps?.listing.find(y => y.name === name);
  if (!x || x.busy || !confirm(x.question)) return;
  x.busy = T("One moment"); draw();
  try { const d = await api("restart", {name}); if (d.apps) D.apps = d.apps; }
  catch (y) { if (y.login) return signIn(); x.busy = null; tell(y.said ? y.message : T("That didn't go through, try again.")); }
  draw(); load();
}
page.addEventListener("click", ev => { const b = ev.target.closest("[data-restart]"); if (b) restart(b.dataset.restart); });
