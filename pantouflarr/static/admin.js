"use strict";
// The administrator's Admin tab: disk space and family; and "Needs attention", on the home screen. Shares the tools of app.js.
const weight = o => size(o).join(" ");
const PANELS = [["storage", T("Storage")], ["family", T("Family")], ["apps", T("Apps")]], PANEL_VIEWS = {apps: () => appsView(), storage: () => storageView(), family: () => familyView()};
let panel = "storage";
try { panel = localStorage.panel || panel; } catch {}
const myPanels = () => PANELS.filter(([k]) => k === "family" || D.modules?.[k]);
const currentPanel = () => (myPanels().find(([k]) => k === panel) || myPanels()[0])[0];
const adminView = () => myPanels().length < 2 ? familyView() : `<header><h1>${T`Administration`}</h1></header><div class="narrow"><div class="segmented sliding n${myPanels().length}" role="group" aria-label="${T`Section`}">${myPanels().map(([k, t]) => `<button id="panel-${k}" data-panel="${k}" aria-pressed="${k === currentPanel()}">${t}</button>`).join("")}</div></div>${PANEL_VIEWS[currentPanel()]()}`;

// storage: what can go, according to what everyone has watched
const CAUSES = {never: [T("Never watched"), T("Nobody has started them")], seen: [T("Already watched"), T("Finished by everyone who started them")], abandoned: [T("Abandoned"), T("Started, then nothing for three months")]};
const picked = new Set();
let cause = "never", shown = 20;
const sinceWhen = j => j < 60 ? T`${j} days` : j < 700 ? T`${Math.round(j / 30.4)} months` : T`${Math.round(j / 365)} years`;
const monthOf = d => d.toLocaleDateString(LOCALE, {month: "long", year: "numeric"});
function storageView() {
  const p = D.storage;
  if (!p) return `<p class="soft">${p === null ? T("Jellyfin, Sonarr, Radarr or qBittorrent is not responding right now.") : T("Working out the space")}</p>`;
  const q = p.disk, pct = q && Math.round(q.used / q.total * 100), [x, u] = q ? size(Math.max(0, q.total - q.used)) : [], [y, v] = q ? size(q.total) : [];
  const pace = p.full ? T`At this rate, full around ${monthOf(new Date(p.full + "T12:00:00"))}` : p.state === "stable" ? T("It is not filling up at the moment") : "";
  if (!p.listing.some(t => t.cause === cause)) cause = p.listing[0]?.cause || cause;
  const l = p.listing.filter(t => t.cause === cause), chosen = p.listing.filter(t => picked.has(t.name));
  const row = t => { const on = picked.has(t.name), who = t.cause === "abandoned" ? t.started : t.seen;
    const under = [weight(t.size), t.seasons > 1 ? T`${t.seasons} seasons` : "", T`here for ${sinceWhen(t.age)}`, t.who ? T`requested by ${t.who}` : ""].filter(Boolean).join(", ");
    const seen = [who.length ? `${t.cause === "abandoned" ? T`Started by ${asList(who)}` : T`Watched by ${asList(who)}`}${t.latest ? `, ${monthOf(new Date(t.latest * 1000))}` : ""}` : "", t.only ? T("You are the only one sharing it") : ""].filter(Boolean).join(". ");
    return `<li><button class="row choose" data-picked="${e(t.name)}" aria-pressed="${on}" ${p.busy ? "disabled" : ""}><img src="${e(t.image)}" alt="" loading="lazy"><span class="m"><span class="t">${e(t.title)}${t.season !== null ? T`, season ${t.season}` : ""}</span><span class="soft small r">${e(under)}</span>${seen ? `<span class="soft small r">${e(seen)}</span>` : ""}</span><span class="checkbox" aria-hidden="true">${on ? svg('<path d="M5 12l5 5 9-10"/>', 18) : ""}</span></button></li>`; };
  return `<section class="narrow tight">${q ? `<p class="nb">${x} ${u} <small>${T`free of ${y} ${v}`}</small></p><div class="gauge" role="img" aria-label="${T`${pct}% used`}"><i data-l="${pct}"></i></div>` : `<p class="soft">${T`The disk size cannot be read.`}</p>`}${pace ? `<p class="soft">${pace}</p>` : ""}<p class="soft small">${p.parts.map(g => `${e(g.name)} ${weight(g.size)}`).join(", ")}</p></section>
    <section class="narrow tight">${h2(T("Free up space"))}<div class="chips" role="group" aria-label="${T`Reason`}">${Object.entries(CAUSES).map(([k, [t]]) => { const n = p.listing.filter(z => z.cause === k).length; return n ? `<button class="chip" id="why-${k}" data-why="${k}" aria-pressed="${k === cause}">${t} (${n})</button>` : ""; }).join("")}</div>
    ${l.length ? `<p class="soft small">${CAUSES[cause][1]}${cause === "never" && p.since ? T` since ${monthOf(new Date(p.since * 1000))}, when the Jellyfin history starts` : ""}${T`. ${weight(l.reduce((s, t) => s + t.size, 0))} in total. Favourites, shows still being followed${p.wanted ? T(", titles someone wants to watch") : ""}${p.torrents ? T(" and anything that still has to be shared") : ""} are left out.`}</p>${rows(l.slice(0, shown).map(row))}${l.length > shown ? `<button class="button" id="more-storage">${T`Show more`}</button>` : ""}` : `<p class="soft">${T`Nothing to suggest here.`}</p>`}</section>${
    p.busy ? `<p class="bar glass"><span class="spinner"></span>${e(p.busy)}</p>` : chosen.length ? `<button class="bar glass" id="free">${T`Delete ${plural(chosen.length, "title")}, ${weight(chosen.reduce((s, t) => s + t.size, 0))}`}</button>` : ""}`;
}
async function free() {
  const l = D.storage.listing.filter(t => picked.has(t.name)), names = l.slice(0, 6).map(t => "• " + t.title + (t.season !== null ? T`, season ${t.season}` : "")).join("\n");
  if (!confirm(T`Permanently delete ${plural(l.length, "title")}?\n\n${names}${l.length > 6 ? T`\nand ${l.length - 6} more` : ""}\n\nTheir files are erased${D.storage.torrents ? T(" and they stop being shared") : ""}.`)) return;
  try { await api("storage", {names: l.map(t => t.name)}); picked.clear(); D.storage.busy = T("Deleting"); draw(); load(); }
  catch (x) { if (x.login) return signIn(); tell(x.said ? x.message : T("The deletion was not sent, try again.")); }
}

// ---------- needs attention
let allFixes = false, fixedAt = 0;
const resultsSeen = new Set(), openedAt = Date.now() / 1000;
const working = () => !!D.storage?.busy || !!D.fixes?.listing.some(x => x.busy) || !!D.apps?.listing.some(x => x.busy || x.state === "waiting");
function fixesSection(kind) {
  if (D.fixes === null && !kind) return `<section class="fixes">${h2(T("Needs attention"))}<p class="soft">${T`The list cannot be read right now.`}</p></section>`;
  const l = (D.fixes?.listing || []).filter(x => !kind || x.kind === kind), n = kind || allFixes ? 99 : innerWidth < 900 ? 3 : 5;
  if (!l.length) return "";
  const row = x => {
    const [a, ...b] = x.choices[0]?.what === "ignore" ? [null, ...x.choices] : x.choices, where = x.open && shortcut(x.open), more = (b.length || where) && !x.busy, open = unfolded.has(x.key);
    const text = `<span class="t">${e(x.title)}${more ? svg(open ? '<path d="M6 15l6-6 6 6"/>' : '<path d="M6 9l6 6 6-6"/>', 14) : ""}</span><span class="small r ${x.kind === "outage" ? "trouble" : "soft"}">${e(x.busy || x.reason)}</span>`;
    const action = (c, cl) => `<button class="button ${cl}" id="r-${e(x.key)}-${e(c.what)}" data-fixes="${e(x.key)}" data-what="${e(c.what)}">${e(c.text)}</button>`;
    return `<li><div class="row">${more ? `<button class="m unfold" data-unfold="${e(x.key)}" aria-expanded="${open}">${text}</button>` : `<span class="m">${text}</span>`}${x.busy ? `<span class="spinner" role="img" aria-label="${T`Ongoing`}"></span>` : a ? action(a, "short") : ""}</div>${more && open ? `<div class="choices next">${b.map(c => action(c, "")).join("")}${where ? `<a class="button" href="${e(where.url)}">${T`Open ${e(where.name)}`}</a>` : ""}</div>` : ""}</li>`;
  };
  return `<section class="fixes">${h2(T("Needs attention"))}${rows(l.slice(0, n).map(row))}${l.length > n ? `<button class="button" id="all-fixes">${l.length - n > 1 ? T`Show ${l.length - n} more` : T("Show the last one")}</button>` : ""}</section>`;
}
function announceResults() {
  for (const f of [...(D.fixes?.results || []), ...(D.storage?.results || []), ...(D.apps?.results || [])]) if (!resultsSeen.has(f.n)) { resultsSeen.add(f.n); if (f.at > openedAt) tell(f.text); }
}
async function fixes(key, what) {
  const x = D.fixes?.listing.find(y => y.key === key), c = x?.choices.find(y => y.what === what);
  if (!c || x.busy || c.question && !confirm(c.question)) return;
  x.busy = T("One moment"); fixedAt = Date.now(); draw();
  try { const d = await api("fixes", {key, what}); fixedAt = Date.now(); if (d.fixes) D.fixes = d.fixes; }
  catch (y) { if (y.login) return signIn(); x.busy = null; tell(y.said ? y.message : T("That didn't go through, try again.")); }
  draw(); load();
}
page.addEventListener("click", ev => {
  const b = ev.target.closest("button");
  if (!b) return;
  if (b.dataset.fixes) return fixes(b.dataset.fixes, b.dataset.what);
  if (b.id === "all-fixes") { allFixes = true; return draw(); }
  if (b.dataset.panel) { panel = b.dataset.panel; try { localStorage.panel = panel; } catch {} draw(); return load(); }
  if (b.dataset.cause) { cause = b.dataset.cause; shown = 20; return draw(); }
  if (b.dataset.picked) { const k = b.dataset.picked; picked.has(k) ? picked.delete(k) : picked.add(k); return draw(); }
  if (b.id === "more-storage") { shown += 40; return draw(); }
  if (b.id === "free") return free();
});
