"use strict";
const $ = s => document.querySelector(s), page = $("#page"), announcement = $("#announcement");
const e = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const svg = (p, t = 24) => `<svg aria-hidden="true" width="${t}" height="${t}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${p}</svg>`;
const TABS = arrangeTabs({
  home: [T("Home"), '<path d="M4 11l8-7 8 7v8a1 1 0 0 1-1 1h-4v-6H9v6H5a1 1 0 0 1-1-1z"/>'],
  requests: [T("Requests"), '<path d="M4 13l3-8h10l3 8v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1z"/><path d="M4 13h5a3 3 0 0 0 6 0h5"/>'],
  search: [T("Search"), '<circle cx="11" cy="11" r="6.500"/><path d="M16 16l4.500 4.500"/>'],
  transfers: [T("Transfers"), '<path d="M8 4v16M4 8l4-4 4 4M16 20V4M12 16l4 4 4-4"/>'],
  family: [T("Family"), '<circle cx="9" cy="8" r="3.200"/><path d="M3.500 19a5.500 5.500 0 0 1 11 0M16 5.200a3 3 0 0 1 0 5.600M17.500 14.200a5.500 5.500 0 0 1 3 4.800"/>'],
});
let D = {}, seen = 0, offline = false, busy = false, timer, pending = new Set();
try { const g = JSON.parse(localStorage.pantouflarr || "null"); if (g) [D, seen] = [g.D, g.seen]; } catch {}

const num = (x, d = 1) => x.toLocaleString(LOCALE, {maximumFractionDigits: x < 10 ? d : 0});
const size = o => o >= 2 ** 40 ? [num(o / 2 ** 40), T("TB")] : o >= 2 ** 30 ? [num(o / 2 ** 30), T("GB")] : [Math.max(1, Math.round(o / 2 ** 20)), T("MB")];
const dayOf = d => new Date(d.getFullYear(), d.getMonth(), d.getDate());
function day(iso) {
  const d = new Date(iso), n = Math.round((dayOf(d) - dayOf(new Date())) / 864e5);
  if (n === 0) return T("today");
  if (n === 1) return T("tomorrow");
  if (n === -1) return T("yesterday");
  if (n < 0 && n > -7) return d.toLocaleDateString(LOCALE, {weekday: "long"});
  if (n > 0) return d.toLocaleDateString(LOCALE, {weekday: "short", day: "numeric", month: "long"});
  return d.toLocaleDateString(LOCALE, {day: "numeric", month: "short", ...(n < -300 ? {year: "numeric"} : {})});
}
// address of a title's page: #details/movie/945961 or #details/tv/2316/3 (the season one comes from)
const currentDetails = () => { const m = location.hash.match(/^#details\/(movie|tv)\/(\d+)(?:\/(\d+))?$/); return m && {kind: m[1], id: +m[2], season: m[3], key: `${m[1]}/${m[2]}`}; };
const tab = () => currentDetails() ? "details" : currentBook() && D.modules?.books !== false ? "book" : location.hash === "#rate" && D.modules?.ratings !== false ? "rate" : location.hash === "#profile" ? "profile" : tabOf(location.hash.slice(1));
const tabOf = h => myTabs().includes(h) ? h : "home";
const h2 = t => `<h2>${t}</h2>`;
const outage = what => `<p class="soft">${T`${what} is not responding right now.`}</p>`;
const block = (title, d, what, f, more = "") => d === undefined ? "" : `<section class="${more}">${h2(title)}${d === null ? outage(what) : f(d)}</section>`;
const rows = l => `<ul class="rows">${l.join("")}</ul>`;

// what is playing right now, for the administrator
const rightNow = () => (D.watching || []).map(x => {
  const title = `<b>${e(x.title)}</b>`;
  const t = `${svg(x.pause ? '<path d="M9 6v12M15 6v12"/>' : '<path d="M8 5.500l10 6.500-10 6.500z"/>', 15)}<span>${x.pause ? T`${e(x.who)} paused ${title}` : T`${e(x.who)} is watching ${title}`}${x.detail ? `, ${e(x.detail)}` : ""}</span>`;
  return x.link ? `<a class="direct" href="${e(x.link)}">${t}</a>` : `<p class="direct">${t}</p>`;
}).join("");
// what comes out soon, according to Sonarr and Radarr
function releases() {
  if (!D.releases?.length) return "";
  const [a, ...r] = D.releases;
  return `<section>${h2(T("Next release"))}<a class="hero" href="${e(a.link)}">${a.background ? `<img src="${e(a.background)}" alt="">` : ""}<span><span><strong>${e(a.title)}</strong>${e(a.detail)}</span><b>${day(a.at)}</b></span></a>${
    r.length ? rows(r.map(x => `<li><a class="row" href="${e(x.link)}"><span class="m"><span class="t">${e(x.title)}</span><span class="soft small">${e(x.detail)}</span></span><span class="d">${day(x.at)}</span></a></li>`)) : ""}</section>`;
}
// without an upcoming release, the latest arrival is large if it has a wide image, the others follow
function arrived() {
  const l = D.arrived, [a, ...b] = l || [];
  if (!a?.background || D.releases?.length) return block(T("Just added"), l, "Jellyfin", () => a ? rail(l) : `<p class="soft">${T`Nothing yet.`}</p>`);
  return `<section>${h2(T("Latest arrival"))}<a class="hero" href="${e(a.link)}"><img src="${e(a.background)}" alt=""><span><span><strong>${e(a.title)}</strong>${e(a.detail || "")}</span><b>${day(a.at)}</b></span></a></section>${b.length ? `<section>${h2(T("Just before"))}${rail(b)}</section>` : ""}`;
}
const rail = l => `<div class="rail">${l.map(x => `<a class="poster" href="${e(x.link)}"><img src="${e(x.poster)}" alt="" loading="lazy"><span class="t">${e(x.title)}</span><span class="soft">${e(x.detail || day(x.at))}</span></a>`).join("")}</div>`;
// films, shows and books in a single list
const requests = () => [...(D.requests || []), ...(D.books?.requests || []).map(x => ({...x, book: true}))].sort((a, b) => (b.kind === "waiting") - (a.kind === "waiting") || new Date(b.at) - new Date(a.at));
const requestRows = l => rows(l.map(x => x.book ? bookRequest(x) : request(x)));
const request = x => `<li><a class="row" href="${e(x.link)}">${x.poster ? `<img src="${e(x.poster)}" alt="" loading="lazy">` : `<span class="blank"></span>`}<span class="m"><span class="t">${e(x.title)}</span><span class="soft small">${e([isAdmin() && x.who, x.seasons, day(x.at)].filter(Boolean).join(", "))}</span></span>${x.kind === "waiting" ? "" : `<span class="d ${x.kind === "neutral" ? "" : x.kind}">${e(x.state)}</span>`}</a>${
  x.kind === "waiting" ? `<div class="choices"><button class="button full" data-id="${x.id}" data-r="approve" ${pending.has(x.id) ? "disabled" : ""}>${T`Approve`}</button><button class="button" data-id="${x.id}" data-r="decline" ${pending.has(x.id) ? "disabled" : ""}>${T`Decline`}</button></div>` : ""}</li>`;
const infuse = (kind, id, season) => `infuse://${kind === "tv" ? "series" : "movie"}/${id}${season ? "-" + season : ""}`;
// watching a title that is there: the administrator goes straight to Infuse if they chose it, the others open Jellyfin first
const watchButtons = (kind, tmdb, item, season, full) => {
  const l = [...(D.links?.jellyfin ? [["Jellyfin", jellyfinLink(item)]] : []), ...(D.links?.infuse ? [["Infuse", infuse(kind, tmdb, season)]] : [])];
  if (isAdmin()) l.reverse();
  return l.map(([name, u], i) => `<a class="button ${i || !full ? "" : "full"}" href="${u}">${i ? name : T`Watch on ${name}`}</a>`);
};
const requestButton = (id, title, full) => { const o = pending.has("movie/" + id); return `<button class="button ${full ? "full" : ""}" data-ask="${id}" data-title="${e(title)}" ${o ? "disabled" : ""}>${o ? T("Sending") : T("Request")}</button>`; };
const asList = l => l.length < 2 ? l.join("") : l.slice(0, -1).join(", ") + T(" and ") + l[l.length - 1];
const seasonsText = l => l.length === 1 ? T`season ${l[0]}` : T`seasons ${asList(l)}`;
const jellyfinLink = id => `${D.links.jellyfin}/web/#/details?id=${e(id)}`;
const F = {}, N = {}, checked = {}, unfolded = new Set();
function detailsView() {
  const q = currentDetails(), f = F[q.key], n = N[q.key], film = q.kind === "movie";
  const back = backButton(), admin = isAdmin();
  if (!f || f.error) return `${back}<header><h1>${f ? T("Page unavailable") : T("Loading")}</h1>${f ? `<p class="soft">${e(f.error)}</p>` : ""}</header>`;
  const at = f.arrived ? day(f.arrived) : "";
  const missing = f.closed ? [] : (f.seasons || []).filter(s => s.state === "missing" || s.state === "partial"), choices = [...(checked[q.key] || [])].filter(k => missing.some(s => s.n === k)).sort((a, b) => a - b);
  // buttons
  const buttons = [];
  if (f.present && !f.closed) {
    buttons.push(...watchButtons(q.kind, q.id, f.item, f.available?.[q.season] ? q.season : "", true).slice(0, admin ? 1 : 2));
  } else if (f.present === false && film) buttons.push(f.request ? `<span class="button fixed">${T`Already requested`}</span>` : requestButton(q.id, f.title, true));
  // the page of the title in the place where it is rated
  const diary = D.modules?.ratings && diaryFor(q.kind), page = diary && diary.link(q, n);
  if (page && (admin || diary.state(D.me?.tracking || {}))) buttons.push(`<a class="button" href="${e(page)}">${diary.name}</a>`);
  // ratings
  const cells = [];
  const rating = (name, v, scale, more = "") => v != null && cells.push(`<div><span class="nb">${v}<small> ${scale}</small></span><span class="soft small">${name}${more}</span></div>`);
  const dec = (x, d) => x.toLocaleString(LOCALE, {minimumFractionDigits: d, maximumFractionDigits: d});
  if (n?.rate?.rating) rating(T("Your rating"), (n.rate.rating / 2).toLocaleString(LOCALE), "/ 5", n.rate.seen ? `, ${day(n.rate.seen + "T12:00:00")}` : "");
  for (const [name, v, scale] of n?.more || []) rating(e(name), dec(v, 1), e(scale));
  if (n?.imdb != null) rating("IMDb", dec(n.imdb, 1), "/ 10");
  if (f.tmdb_rating != null && (!film || n && n.imdb == null)) rating("TMDB", dec(f.tmdb_rating, 1), "/ 10");
  if (n) { rating("Rotten Tomatoes", n.critics, "%"); rating(T("RT audience"), n.public, "%"); }
  const ratings = cells.length ? `<div class="ratings">${cells.join("")}</div>` : n ? `<p class="soft">${T`No rating found.`}</p>` : `<p class="soft">${T`Loading ratings`}</p>`;
  // who watched
  const seen = (f.watched || []).filter(v => v.state !== "no").sort((a, b) => (b.at || "").localeCompare(a.at || "")), not = (f.watched || []).filter(v => v.state === "no").map(v => v.name);
  const seenRow = v => { const pct = film ? v.pct : v.total ? Math.round(v.watched / v.total * 100) : 0;
    return `<li><div class="row"><span class="m"><span class="t">${e(v.name)}</span><span class="soft small r">${film ? v.state === "seen" ? T("Watched to the end") : T`Stopped at ${v.pct}%` : T`${plural(v.watched, "episode")} out of ${v.total}` + (v.latest ? T`, latest: ${e(v.latest)}` : "")}</span>${v.state === "busy" ? `<span class="gauge progress" role="img" aria-label="${percent(pct)}"><i data-l="${pct}"></i></span>` : ""}</span><span class="d ${v.state === "seen" ? "ok" : "soft"}">${v.at ? day(v.at) : v.state === "seen" ? T("Watched") : ""}</span></div></li>`; };
  const views = f.present && !admin ? seen.length ? `<section>${h2(T("Where you are"))}${rows(seen.map(seenRow))}</section>` : "" : f.present ? `<section>${h2(T("Who has watched it"))}${seen.length ? rows(seen.map(seenRow)) : ""}${not.length ? `<p class="soft">${seen.length ? T`Not yet: ${e(asList(not))}` : T("Nobody yet.")}</p>` : ""}</section>` : "";
  // requests
  const requests = !admin && !f.requests.length ? "" : `<section>${h2(admin ? T("Who requested it") : T("Your request"))}${f.requests.length ? rows(f.requests.map(d => `<li><div class="row"><span class="m"><span class="t">${e(d.who)}</span><span class="soft small">${e([d.seasons.length ? seasonsText(d.seasons) : "", day(d.at)].filter(Boolean).join(", ")).replace(/^s/, "S")}</span></span><span class="d ${d.kind === "neutral" || d.kind === "waiting" ? "" : d.kind}">${e(d.state)}</span></div></li>`)) : `<p class="soft">${T`No request in Seerr.`}</p>`}</section>`;
  // seasons
  const words = {available: T("On Jellyfin"), requested: T("Requested"), partial: T("Incomplete"), missing: ""};
  const seasons = f.seasons?.length ? `<section>${h2(T("Seasons"))}${rows(f.seasons.map(s => { const c = s.state === "missing" || s.state === "partial";
    const text = `<span class="m"><span class="t">${T`Season ${s.n}`}</span><span class="soft small">${e([s.year, s.here && s.here < s.episodes ? T`${s.here} of ${s.episodes} episodes` : plural(s.episodes, "episode")].filter(Boolean).join(", "))}</span></span>`;
    return `<li>${c ? `<button class="row choose" data-season="${s.n}" aria-pressed="${choices.includes(s.n)}">${text}<span class="d">${words[s.state]}</span><span class="checkbox" aria-hidden="true">${choices.includes(s.n) ? svg('<path d="M5 12l5 5 9-10"/>', 18) : ""}</span></button>` : `<div class="row">${text}<span class="d ${s.state === "available" ? "ok" : ""}">${words[s.state]}</span></div>`}</li>`; }))}${
    missing.length ? `<button class="button" data-ask-seasons ${!choices.length || pending.has(q.key) ? "disabled" : ""}>${pending.has(q.key) ? T("Sending") : choices.length ? choices.length > 1 ? T`Request seasons ${asList(choices)}` : T`Request season ${choices[0]}` : T("Choose a season to request")}</button>` : ""}</section>` : "";
  // file
  const v = f.file, info = (k, t) => t ? `<div><dt class="soft">${k}</dt><dd>${e(t)}</dd></div>` : "";
  const infos = `<section>${h2(T("Details"))}<dl>${info(film ? T("Directed by") : T("Created by"), asList(f.by))}${info(T("Original title"), f.original !== f.title ? f.original : "")}${info(T("Released"), f.release ? new Date(f.release + "T12:00:00").toLocaleDateString(LOCALE, {day: "numeric", month: "long", year: "numeric"}) : "")}${!film ? info(T("Status"), f.finished ? T("Ended") : T("Ongoing")) : ""}${info(T("On the server"), f.arrived ? at === T("yesterday") || at === T("today") ? T`Since ${at}` : T`Here since ${new Date(f.arrived).toLocaleDateString(LOCALE, {day: "numeric", month: "long", year: "numeric"})}` : "")}${v ? info(T("Picture"), v.video) + info(T("Languages"), v.audio.join(", ")) + info(T("Subtitles"), v.under.join(", ")) + info(T("Size"), size(v.size).join(" ") + (v.nb > 1 ? T` for ${v.nb} episodes` : "")) : ""}</dl></section>`;
  const casting = f.cast.length ? `<section>${h2(T("Cast"))}<div class="rail people">${f.cast.map(a => `<div>${a.photo ? `<img src="https://image.tmdb.org/t/p/w185${e(a.photo)}" alt="" loading="lazy">` : `<span class="round"></span>`}<span class="t">${e(a.name)}</span><span class="soft">${e(a.role)}</span></div>`).join("")}</div></section>` : "";
  return `${back}<div class="details"><div class="banner">${f.background ? `<img class="background" src="https://image.tmdb.org/t/p/w1280${e(f.background)}" alt="">` : ""}<div class="who">${f.poster ? `<img src="https://image.tmdb.org/t/p/w342${e(f.poster)}" alt="">` : ""}<div><h1>${e(f.title)}</h1><p class="soft">${e([f.year, f.duration && filmLength(f.duration), film ? "" : plural(f.seasons.length, "season")].filter(Boolean).join(", "))}<br>${e(f.genres.join(", "))}</p></div></div></div>
    ${buttons.length ? `<div class="actions">${buttons.join("")}</div>` : ""}${f.closed ? `<p class="soft">${T`Already on the server, in a library that is not open to you.`}</p>` : ""}${f.present === null ? outage("Jellyfin") : ""}
    <div class="two"><div>${`<section>${h2(T("Ratings"))}${ratings}${rateOnDetails(q, f, n)}</section>`}${views}${requests}${seasons}</div><div>${f.summary ? `<section>${h2(T("Overview"))}<p>${e(f.summary)}</p>${f.trailer ? `<a class="button" href="${e(f.trailer)}">${T`Trailer`}</a>` : ""}</section>` : ""}${infos}</div></div>${casting}</div>`;
}
async function loadDetails(reread) {
  const q = currentDetails();
  if (!q) return;
  const read = async (what, where) => { try { where[q.key] = await api(`${what}?kind=${q.kind}&id=${q.id}${reread === true && what === "ratings" ? "&reread=1" : ""}`); } catch (x) { if (x.login) return signIn(); if (!where[q.key]) where[q.key] = {error: x.said ? x.message : T("The server is not responding, try again.")}; } if (currentDetails()?.key === q.key) draw(); };
  await Promise.all([read("details", F), read("ratings", N)]);
}
async function ask(kind, id, title, seasons) {
  const key = `${kind}/${id}`;
  if (pending.has(key)) return;
  pending.add(key); draw();
  try {
    const r = await api("ask", {kind, id, ...(seasons ? {seasons} : {})});
    if (r.waiting) tell(T`“${title}” requested, awaiting approval`); else
    tell(seasons ? T`“${title}”, ${seasonsText(seasons)}: request sent` : T`“${title}” requested, the search has started`);
    extensions.forEach(x => x.asked?.(kind, id));
    if (F[key] && !F[key].error) { F[key].request = true; F[key].seasons?.forEach(s => { if (seasons?.includes(s.n)) s.state = "requested"; }); }
    delete checked[key];
  } catch (x) { if (x.login) return signIn(); tell(x.said ? x.message : T("The request was not sent, try again.")); }
  pending.delete(key); draw();
  if (currentDetails()) loadDetails(); else load();
}
const VIEWS = {
  search: searchView,
  details: detailsView,
  home: () => {
    const l = requests(), att = l.filter(x => x.kind === "waiting"), left = l.filter(x => x.kind !== "waiting"), n = left.filter(x => x.kind === "neutral" && x.raw !== 3).length;
    const under = offline ? T`Offline, last known state ${day(seen)}` : att.length ? T`${plural(att.length, "request")} to approve` : n ? T`${plural(n, "request")} in progress` : T("Nothing pending");
    const head = isAdmin() && D.modules?.apps && !offline ? serverHeader() : `<header><h1>${T`Hello ${e(D.me?.name || "")}`}</h1><p class="soft">${under}</p>${offline ? "" : rightNow()}</header>`;
    return `${head}<div class="two"><div>${att.length ? `<section class="approve">${h2(T("To approve"))}${requestRows(att)}</section>` : ""}${releases()}${arrived()}${latestBooks()}</div><div>${isAdmin() ? figures() + fixesSection() : ""}${extensionsAt("home")}${ratingReminder()}${
      D.requests === null && !l.length ? `<section>${h2(T("Requests"))}${outage("Seerr")}</section>` : `<section>${h2(isAdmin() ? T("Requests") : T("Your requests"))}${left.length ? requestRows(left.slice(0, 4)) : `<p class="soft">${D.modules?.book_requests ? T("Nothing yet. Find a film, a show or a book to request.") : T("Nothing yet. Find a film or a show to request.")}</p><a class="button" href="#search">${T`Search`}</a>`}${left.length > 4 ? `<a class="button" href="#requests">${T`All requests`}</a>` : ""}</section>`}${isAdmin() ? sharing() : memberShortcuts()}</div></div>${isAdmin() ? launcher() : ""}`;
  },
  requests: () => {
    const l = requests(), n = l.filter(x => x.kind === "waiting").length;
    const under = D.requests === undefined ? T("Loading") : D.requests === null ? T("Seerr is not responding right now") : !l.length ? T("Nothing yet. Find a title in Search to request it.") : !isAdmin() ? T("Everything you have requested") : n ? T`${n} to approve` : T("Nothing to approve");
    return `<header><h1>${T`Requests`}</h1><p class="soft">${under}</p></header><div class="narrow column">${l.length ? requestRows(l) : ""}</div>`;
  },
  family: adminView,
  transfers: transfersView,
  book: bookView,
  rate: rateView,
  profile: profileView,
  ...Object.fromEntries(extensions.filter(x => x.tab).map(x => [x.tab, x.view])),
};

let latest = "";
const filmLength = m => m < 60 ? T`${m} min` : m % 60 ? T`${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min` : T`${m / 60} h`;
// updates buttons without creating them again
function refresh(here, html) {
  const t = document.createElement("template"); t.innerHTML = html;
  [...t.content.firstElementChild.children].forEach((x, i) => {
    const y = here.children[i];
    for (const a of ["aria-current", "aria-pressed"]) x.hasAttribute(a) ? y.setAttribute(a, x.getAttribute(a)) : y.removeAttribute(a);
    if (y.innerHTML !== x.innerHTML) y.innerHTML = x.innerHTML;
  });
}
function draw() {
  if (extensionTab(tab())?.frozen?.()) return;
  const o = tab(), att = requests().filter(x => x.kind === "waiting").length, here = isDetail(o) ? from : o;
  // a form being filled in must not be wiped by a refresh
  if (o === draw.before && [...document.querySelectorAll("[data-entry] :is(input:not([hidden]),textarea)")].some(x => x.value || x === document.activeElement)) return;
  const nav = `<nav class="tabs glass sliding n${myTabs().length}" aria-label="${T`Navigation`}">${myTabs().map(k => [k, k === "family" && myPanels().length > 1 ? [T("Admin"), '<path d="M4 7h9M19 7h1M4 17h1M11 17h9"/><circle cx="16" cy="7" r="2.500"/><circle cx="8" cy="17" r="2.500"/>'] : TABS[k]]).map(([k, [n, i]]) =>
    `<a href="#${k}" ${k === here ? 'aria-current="page"' : ""}>${svg(i)}${n}${k === "requests" && att ? `<span class="badge" aria-label="${T`${att} to approve`}">${att}</span>` : ""}</a>`).join("")}</nav>`;
  const view = (isDetail(o) ? "" : profileButton()) + VIEWS[o](), html = nav + view;
  tint(); announceResults();
  if (html === latest) return;
  // keep the position of the poster rail and the active element from one refresh to the next
  const rails = [...document.querySelectorAll(".rail")].map(x => x.scrollLeft), active = document.activeElement, key = active?.getAttribute?.("href"), id = active?.dataset?.id, th = active?.dataset?.themeChoice, r = active?.dataset?.r, seasonId = active?.dataset?.season, wasBack = "back" in (active?.dataset || {});
  // the bar stays in place from one screen to the next: this is what lets the bubble slide
  if ($(".tabs")?.children.length !== myTabs().length) page.innerHTML = `${nav}<main></main>`;
  else refresh($(".tabs"), nav);
  const main = $("main");
  if (o === "search" && $("#field")) { // the search field stays in place, otherwise the keyboard closes at every letter
    const t = document.createElement("template"); t.innerHTML = html;
    refresh($("#types"), t.content.querySelector("#types").outerHTML);
    $("#found").innerHTML = t.content.querySelector("#found").innerHTML;
    for (const k of ["placeholder", "aria-label"]) $("#field").setAttribute(k, t.content.querySelector("#field").getAttribute(k));
  } else main.innerHTML = view;
  latest = html;
  document.querySelectorAll("[data-l]").forEach(i => i.style.width = i.dataset.l + "%");
  if (o === draw.before) document.querySelectorAll(".rail").forEach((x, i) => { if (rails[i]) x.scrollLeft = rails[i]; });
  draw.before = o;
  if (active?.isConnected && active !== document.body) return;
  const target = active?.dataset?.unfold ? [...document.querySelectorAll("[data-unfold]")].find(b => b.dataset.unfold === active.dataset.unfold) : active?.id ? document.getElementById(active.id) : th ? $(`[data-theme-choice="${th}"]`) : wasBack ? $("[data-back]") : seasonId ? $(`[data-season="${seasonId}"]`) : id ? $(`button[data-id="${id}"][data-r="${r}"]`) : key ? [...document.querySelectorAll("a")].find(a => a.getAttribute("href") === key) : null;
  target?.focus({preventScroll: true});
}
function tell(t) { announcement.textContent = t; clearTimeout(tell.t); tell.t = setTimeout(() => announcement.textContent = "", 5000); }

async function api(path, body) {
  const r = await fetch("api/" + path, body ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {signal: AbortSignal.timeout(40000)});
  const d = await r.json().catch(() => ({}));
  if (r.status === 401) throw Object.assign(new Error("sign-in"), {login: true});
  if (!r.ok) throw Object.assign(new Error(d.error || T("The server is not responding.")), {said: true});
  return d;
}
function keep() { seen = Date.now(); try { localStorage.pantouflarr = JSON.stringify({D: {...D, family: undefined, storage: undefined, transfers: undefined, apps: undefined}, seen}); } catch {} }
let requestsAt = 0;
async function load() {
  clearTimeout(timer);
  if (busy) return;
  busy = true;
  const start = Date.now();
  try {
    const d = await api("state" + ({family: `?blocks=${currentPanel()},requests,books`, transfers: "?blocks=transfers,fixes,requests,books", rate: "?blocks=rate,requests,books", home: ""}[tab()] ?? `?blocks=${[...extensionTab(tab())?.blocks || [], "requests", "books"]}`));
    if (start < requestsAt) delete d.requests; // an answer has just been given: this state is already old
    if (start < fixedAt) delete d.fixes;
    Object.assign(D, d); offline = false; keep(); draw();
  } catch (x) {
    if (x.login) { busy = false; return signIn(); }
    offline = true; if (seen) draw(); else page.innerHTML = `<main><header><h1>${T`Offline`}</h1><p class="soft">${T`The server is not responding. Trying again in a few seconds.`}</p></header></main>`;
  }
  busy = false;
  if (!document.hidden) timer = setTimeout(load, working() || tab() === "book" && underway() ? 4000 : {transfers: 5000, family: 30000, profile: 120000, details: 120000, search: 60000}[tab()] || (extensionTab(tab()) ? 120000 : 20000));
}
function signIn() {
  D = {}; query = ""; found.clear(); picked.clear(); [F, N, checked, L, A, entry, former].forEach(o => Object.keys(o).forEach(k => delete o[k])); seen = 0; latest = ""; localStorage.removeItem("pantouflarr"); clearTimeout(timer);
  passwordOpen = false;
  if (codeInvite()) return signUp();
  page.innerHTML = `<main><form class="gate"><header><h1>${T`Pantouflarr`}</h1><p class="soft">${T`Your Jellyfin name and password.`}</p></header>
    <label>${T`First name`}<input name="name" autocomplete="username" autocapitalize="none" autocorrect="off" spellcheck="false" required></label>
    <label>${T`Password`}<input name="password" type="password" autocomplete="current-password" required></label>
    <button class="button full">${T`Sign in`}</button><p class="trouble" role="alert"></p><a class="link" href="#invitation">${T`I have an invitation code`}</a></form></main>`;
  $("form.gate").onsubmit = async ev => {
    ev.preventDefault();
    const f = ev.target, b = f.querySelector("button"), m = f.querySelector("[role=alert]");
    b.disabled = true; m.textContent = "";
    try { await api("login", {name: f.name.value, password: f.password.value}); signedIn(); }
    catch (x) { m.textContent = x.said ? x.message : T("The server is not responding, try again."); b.disabled = false; }
  };
}
function signedIn() {
  page.innerHTML = `<main><header><h1>${T`Pantouflarr`}</h1><p class="soft">${T`Loading`}</p></header></main>`;
  load(); loadDetails(); loadBook(); prepareNotifications();
}
page.addEventListener("click", async ev => {
  const b = ev.target.closest("button");
  if (!b) return;
  if (b.dataset.themeChoice) return chooseTheme(b.dataset.themeChoice);
  if (b.dataset.notifications) return setNotifications(b.dataset.notifications);
  if ("signOut" in b.dataset) { try { await api("sign_out", {}); signIn(); } catch (x) { x.login ? signIn() : tell(T("Signing out did not work, try again.")); } return; }
  if ("back" in b.dataset) return trail ? history.back() : void (location.hash = from);
  if (b.dataset.ask) return ask("movie", +b.dataset.ask, b.dataset.title);
  if (b.dataset.season) { const q = currentDetails(), l = checked[q.key] ||= new Set(), k = +b.dataset.season; l.has(k) ? l.delete(k) : l.add(k); return draw(); }
  if ("askSeasons" in b.dataset) { const q = currentDetails(); return ask("tv", q.id, F[q.key].title, [...checked[q.key]].sort((a, b) => a - b)); }
  if (b.dataset.unfold) { const k = b.dataset.unfold; unfolded.has(k) ? unfolded.delete(k) : unfolded.add(k); return draw(); }
  if (!b.dataset.id) return;
  const id = +b.dataset.id, x = D.requests.find(d => d.id === id), yes = b.dataset.r === "approve";
  if (!yes && !confirm(T`Decline “${x.title}”, requested by ${x.who}?`)) return;
  pending.add(id); draw();
  try { const d = await api("request", {id, response: b.dataset.r}); requestsAt = Date.now(); if (d.requests) D.requests = d.requests; tell(yes ? T`“${x.title}” approved` : T`“${x.title}” declined`); }
  catch (y) { if (y.login) return signIn(); tell(y.said ? y.message : T("The answer did not go through, try again.")); }
  pending.delete(id); draw(); load();
});
// a missing image leaves a plain background rather than a broken icon
page.addEventListener("error", ev => { if (ev.target.tagName === "IMG") ev.target.style.visibility = "hidden"; }, true);
// back from a title's page: the previous screen returns, at the same height
let from = currentDetails() ? "home" : isDetail(tab()) ? "home" : tab(), trail = 0;
const heights = {};
history.scrollRestoration = "manual";
addEventListener("scroll", () => { heights[location.hash] = scrollY; }, {passive: true});
addEventListener("hashchange", ev => {
  if ($("form.gate")) return codeInvite() || /^#invitation/.test(new URL(ev.oldURL).hash) ? signIn() : undefined;
  const before = new URL(ev.oldURL).hash, o = tab(), detail = isDetail(o);
  if (o !== "profile") passwordOpen = false;
  if (detail) trail++; else { trail = 0; from = o; }
  const h = /^#(details|book)\/|^#(profile|rate)$/.test(before) && !detail ? heights[location.hash] || 0 : 0;
  draw(); scrollTo(0, h); load(); loadDetails(); loadBook();
  if (o === "search") launch(0); // a request may have left in the meantime
});
document.addEventListener("visibilitychange", () => { if (document.hidden) clearTimeout(timer); else if (!$("form.gate")) load(); });
if (seen && !codeInvite()) draw(); else page.innerHTML = `<main><header><h1>${T`Pantouflarr`}</h1><p class="soft">${T`Loading`}</p></header></main>`;
load(); loadDetails(); loadBook(); prepareNotifications();
