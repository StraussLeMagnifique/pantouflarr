"use strict";
// What has just been watched, to log and rate (#rate), and the Letterboxd and Refract accounts of the profile. Shares the tools of app.js.
const onIphone = /iPhone|iPad/.test(navigator.userAgent) || /Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1;
// the diaries where titles are rated, in the order they are offered. An extension can add one or change one: `only` ("movie" or "tv"), `direct` (linked in one tap, without typing),
// link(q, n) to the title's page, `done` (text), and what it draws itself: card(x, head, no, o), details(x, close, o), typed(x)
const diaries = {letterboxd: {
  name: "Letterboxd", only: "movie", direct: true, state: c => c.letterboxd && T("Connected"), why: () => T("For your films, with the iPhone app"), question: T("Remove Letterboxd?"),
  after: T("Pick the film in Letterboxd, log it, then tap Done."),
  link: q => `https://letterboxd.com/tmdb/${q.id}`,
  typed: x => { const a = $(`[data-letter="${x.key}"]`); if (a) a.href = letterboxdLink(x); },
  card: (x, head, no, o) => `<article class="ratecard">${head(seenOn(x))}${onIphone ? `<div class="chips">${chip(x, "liked", T("Liked it"))}${chip(x, "rewatch", T("Seen before"))}</div>` : ""}
    <div class="actions">${letterButton(x, x.open ? T("Open Letterboxd again") : onIphone ? T("Log in Letterboxd") : T("Open Letterboxd"))}</div>${
    x.open ? `<p class="soft small">${diaries.letterboxd.after}</p><div class="actions"><button class="button" id="done-${x.tmdb}" data-rate="done" data-key="${e(x.key)}" ${o}>${T`Done`}</button>${no}</div>`
      : `${onIphone ? "" : `<p class="soft small">${T`On an iPhone, the date and rating are already filled in when the app opens.`}</p>`}<div class="actions">${no}</div>`}</article>`,
  details: (x, close) => `${onIphone ? `<div class="chips">${chip(x, "liked", T("Liked it"))}${x.day ? chip(x, "logged", T`Add to diary, ${day(x.day + "T12:00:00")}`) : ""}${x.day && entryOf(x).logged ? chip(x, "rewatch", T("Seen before")) : ""}</div>` : ""}
      <p class="soft small">${x.logged ? T("This film is already in your diary. ") : ""}${onIphone ? T("Pick the film in Letterboxd and log it.") : T("On an iPhone, the rating is already filled in when the app opens.")}</p>
      <div class="actions">${letterButton(x, onIphone ? T("Rate in Letterboxd") : T("Open Letterboxd"))}</div><div class="actions">${close}</div>`,
}, refract: {
  name: "Refract", state: c => c.refract && T("Connected"), why: c => c.letterboxd ? T("For your shows") : T("For your shows, and your films without Letterboxd"), label: T("Your Refract key"), attributes: 'type="password" maxlength="210" placeholder="rfk_"',
  help: () => T("In the Refract app, open integrations, then the page for access and connected apps, and create a key with the library:read, history:write and ratings:write permissions."),
  question: T("Remove Refract? The key is erased from here."),
  link: (q, n) => q.kind === "tv" ? n?.refract || `https://getrefract.app/tv/${q.id}` : "",
}};
const myDiaries = () => Object.entries(diaries);
const chip = (x, k, t) => `<button class="chip" id="${k}-${x.tmdb}" data-enter="${k}" data-key="${e(x.key)}" aria-pressed="${entryOf(x)[k]}">${t}</button>`;
const letterButton = (x, t) => `<a class="button full" id="letter-${x.tmdb}" data-letter="${e(x.key)}" href="${e(letterboxdLink(x))}">${t}</a>`;
// official link of the app: the film opens there ready to be logged in the diary, at the right date
function letterboxdLink(x) {
  if (!onIphone) return `https://letterboxd.com/tmdb/${x.tmdb}`;
  const s = entryOf(x), q = {name: x.name, ...(x.day && s.logged ? {date: x.day, rewatch: s.rewatch} : {}), ...(s.liked ? {like: true} : {}), ...(s.rating.film ? {rating: s.rating.film / 2} : {})};
  return "letterboxd://x-callback-url/log?" + Object.entries(q).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");
}
const diaryFor = kind => myDiaries().find(([, c]) => !c.only || c.only === kind)[1];
const anyLinked = () => myDiaries().some(([, c]) => c.state(D.me?.tracking || {}));
const entry = {}; // title -> {rating: {film | show | "2/4": 0 to 10}, liked, rewatch}
const entryOf = x => entry[(x.details ? "details:" : "") + x.key + x.day] ||= {rating: {...x.already}, liked: false, rewatch: x.rewatch, logged: !x.logged};
const former = {}; // titles rated from their page, watched long ago
const toRate = key => tab() === "details" ? former[key] : D.rate.find(y => y.key === key);
const star = '<path d="M12 3.200l2.700 5.600 6.100.8-4.500 4.200 1.100 6.100L12 17l-5.400 2.900 1.100-6.100-4.500-4.200 6.100-.8z"/>';
const five = Array(5).fill(`<svg viewBox="0 0 24 24" aria-hidden="true">${star}</svg>`).join("");
const ratingText = n => n ? T`${(n / 2).toLocaleString(LOCALE)} out of 5` : T("No rating");
// tap or slide, half a star at a time; the hidden slider serves the keyboard and VoiceOver
const stars = (x, what, name) => { const n = entryOf(x).rating[what] || 0;
  return `<span class="stars"><span aria-hidden="true">${five}</span><span class="filled" data-l="${n * 10}" aria-hidden="true">${five}</span><input type="range" min="0" max="10" step="1" value="${n}" id="n-${e(x.key + "-" + what)}" data-stars="${e(x.key)}" data-what="${what}" aria-label="${e(name)}" aria-valuetext="${ratingText(n)}"></span>`; };
const seenOn = x => { const d = new Date(x.day + "T12:00:00"), j = day(d); return /^\d/.test(j) ? T`Watched on ${j}` : T`Watched ${j}`; };
const toDo = () => (D.rate || []).filter(x => !x.done);

function rateCard(x) {
  const s = entryOf(x), o = pending.has("rate:" + x.key) ? "disabled" : "", film = x.kind === "movie";
  const img = x.poster ? `<img src="https://image.tmdb.org/t/p/w185${e(x.poster)}" alt="">` : `<span class="blank"></span>`;
  const head = more => `<div class="head"><a href="#details/${e(x.key)}" tabindex="-1" aria-hidden="true">${img}</a><div><h2 class="title">${e(x.title)}</h2><p class="soft small">${more}</p>${film && !x.done ? stars(x, "film", T`Your rating for ${x.title}`) : ""}</div></div>`;
  if (x.done) return `<article class="ratecard">${head(`${seenOn(x)}<br><span class="ok">${diaries[x.toward]?.done || T("Logged")}</span>`)}</article>`;
  const no = `<button class="button" id="no-${x.tmdb}" data-rate="ignore" data-key="${e(x.key)}" ${o}>${T`Don't rate`}</button>`;
  if (diaries[x.toward]?.card) return diaries[x.toward].card(x, head, no, o);
  const rank = (what, name) => `<li><div class="row"><span class="m">${name}</span>${stars(x, what, T`Your rating, ${name}`)}</div></li>`;
  return `<article class="ratecard">${head(seenOn(x) + (film ? "" : `<br>${plural(x.episodes.length, "episode")}`))}${film ? "" : rows([...x.episodes.map(([a, b]) => rank(`${a}/${b}`, T`S${a} E${b}`)), rank("show", T("The whole show"))])}
    <div class="actions"><button class="button full" id="refract-${x.tmdb}" data-rate="refract" data-key="${e(x.key)}" ${o}>${o ? T("Sending") : T("Log in Refract")}</button></div><div class="actions">${no}</div></article>`;
}
function rateView() {
  const l = D.rate, n = toDo().length, linked = anyLinked();
  return `${backButton()}<header><h1>${T`To rate`}</h1><p class="soft">${l === undefined ? T("Loading") : l === null ? T("Jellyfin is not responding right now.") : n ? T`${plural(n, "title")} to log` : linked ? T("Nothing to rate. What you watch shows up here once you finish it.") : T`Connect ${myDiaries().map(([, c]) => c.name).join(T(" or "))} in your profile.`}</p></header>${
    l?.length ? `<div class="narrow ratecards">${l.map(rateCard).join("")}</div>` : ""}${linked || !D.me ? "" : `<a class="button short" href="#profile">${T`Connect an account`}</a>`}`;
}
// on the title's page: rate something watched long ago, without redoing the history
let rateHere = null;
function rateOnDetails(q, f, n) {
  const v = n?.rate, film = q.kind === "movie", key = q.key;
  if (!v) return "";
  const seen = (f.watched || []).find(y => y.name.toLowerCase() === (D.me?.name || "").toLowerCase() && y.state !== "no");
  if (!v.toward) return seen ? `<a class="button" href="#profile">${T`Connect ${diaryFor(q.kind).name} to rate`}</a>` : "";
  if (toDo().some(x => x.key === key)) return `<a class="button full" href="#rate">${T`Rate`}</a>`;
  const already = v.rating;
  if (rateHere !== key) return `<button class="button" id="rate-here" data-rate-here="${key}">${already ? T("Change your rating") : T("Rate")}</button>`;
  // a film finished at 1 am belongs to the evening before
  const j = film && seen?.state === "seen" && seen.at ? new Date(new Date(seen.at) - 4 * 36e5).toLocaleDateString("sv-SE") : null;
  const x = former[key] = {details: true, toward: v.toward, key, kind: q.kind, tmdb: q.id, title: f.title, name: v.name || f.original || f.title, day: j, rewatch: false, logged: !!v.seen, already: already ? {[film ? "film" : "show"]: already} : {}};
  const o = pending.has("rate:" + key) ? "disabled" : "";
  const close = `<button class="button" id="rate-here" data-rate-here="${key}">${T`Close`}</button>`;
  return `<article class="ratecard">${stars(x, film ? "film" : "show", T`Your rating for ${f.title}`)}${diaries[v.toward].details ? diaries[v.toward].details(x, close, o) : `<p class="soft small">${film ? T("Only the rating goes to Refract.") : T("The rating for the whole show goes to Refract, without touching the episodes you have watched.")}</p>
      <div class="actions"><button class="button full" id="only-${q.id}" data-rate-only="${key}" ${o}>${o ? T("Sending") : T("Rate in Refract")}</button></div><div class="actions">${close}</div>`}</article>`;
}
async function rateOnly(key) {
  const x = former[key], k = "rate:" + key, rating = entryOf(x).rating[x.kind === "movie" ? "film" : "show"] || 0;
  if (pending.has(k)) return;
  if (!rating) return tell(T("Choose a rating first."));
  pending.add(k); draw();
  try { receive(await api("rate", {key, what: "rating", rating})); if (N[key]?.rate) N[key].rate.rating = rating; rateHere = null; tell(T`“${x.title}”: ${ratingText(rating)} in Refract`); }
  catch (y) { if (y.login) { pending.delete(k); return signIn(); } tell(y.said ? y.message : T("That didn't go through, try again.")); }
  pending.delete(k); if ($(".tabs")) draw();
}
// on the home screen
const ratingReminder = () => { const l = toDo();
  return l.length ? `<section class="fixes">${h2(T("To rate"))}${rows(l.slice(0, 3).map(x => `<li><a class="row" href="#rate">${x.poster ? `<img src="https://image.tmdb.org/t/p/w185${e(x.poster)}" alt="" loading="lazy">` : `<span class="blank"></span>`}<span class="m"><span class="t">${e(x.title)}</span><span class="soft small r">${seenOn(x)}${x.episodes ? `, ${plural(x.episodes.length, "episode")}` : ""}</span></span><span class="d">${x.open ? T("To check") : T("Rate")}</span></a></li>`))}${l.length > 3 ? `<a class="button" href="#rate">${T`Show all ${l.length} titles`}</a>` : ""}</section>` : ""; };

// ---------- linked accounts, in the profile
let link = null;
function accountsView() {
  const c = D.me?.tracking;
  if (!c) return "";
  const form = (what, label, help, attributes) => `<form class="entries" data-link="${what}" data-entry><label>${label}<input name="value" ${attributes} autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false" required></label>${help}<button class="button full">${T`Connect`}</button><p class="trouble" role="alert"></p></form>`;
  const account = ([what, k]) => { const state = k.state(c), open = link === what;
    return `<li><div class="row"><span class="m"><span class="t">${k.name}</span><span class="soft small r">${e(state || k.why(c))}</span></span><button class="button short" id="link-${what}" ${state ? `data-unlink="${what}"` : k.direct ? `data-direct="${what}"` : `data-open="${what}" aria-expanded="${open}"`}>${state ? T("Remove") : open ? T("Close") : T("Connect")}</button></div>${!state && open ? form(what, k.label, `<p class="soft small">${k.help()}</p>`, k.attributes) : ""}</li>`; };
  return `<section class="narrow tight" id="accounts">${h2(T("Films and shows you watched"))}<p class="soft">${T`When you finish a film or an episode, Pantouflarr offers to log it and rate it.`}</p>${rows(myDiaries().map(account))}${
    anyLinked() ? `<button class="row choose" id="reminder" aria-pressed="${c.reminder}"><span class="m">${T`Tell me when I finish`}<span class="soft small r">${T`On devices where notifications are turned on`}</span></span><span class="checkbox" aria-hidden="true">${c.reminder ? svg('<path d="M5 12l5 5 9-10"/>', 18) : ""}</span></button>` : ""}</section>`;
}
const receive = d => { D.me.tracking = d.tracking; if (d.rate !== undefined) D.rate = d.rate; };
async function linkAccount(body, ok) {
  try { receive(await api("link", body)); if (ok) tell(ok); draw(); }
  catch (x) { if (x.login) return signIn(); tell(x.said ? x.message : T("That didn't go through, try again.")); }
}

let finger = null; // {i, start, moved}
const aim = ev => {
  const r = finger.i.parentElement.getBoundingClientRect(), v = Math.max(0, Math.min(10, Math.ceil((ev.clientX - r.left) / r.width * 10)));
  if (v !== +finger.i.value) { finger.moved = true; finger.i.value = v; finger.i.dispatchEvent(new Event("input", {bubbles: true})); }
};
page.addEventListener("pointerdown", ev => {
  const z = ev.target.closest(".stars");
  if (!z || ev.button) return;
  z.setPointerCapture(ev.pointerId);
  const i = z.querySelector("input");
  finger = {i, x: ev.clientX, y: ev.clientY, before: +i.value, moved: false};
});
page.addEventListener("pointermove", ev => { if (finger && (finger.sliding ||= Math.abs(ev.clientX - finger.x) > 6)) aim(ev); });
page.addEventListener("pointerup", ev => {
  if (!finger) return;
  aim(ev);
  if (!finger.moved && finger.before) { finger.i.value = 0; finger.i.dispatchEvent(new Event("input", {bubbles: true})); } // tapping the same rating again removes it
  finger = null;
});
page.addEventListener("pointercancel", () => { finger = null; }); // the finger was scrolling the page
page.addEventListener("input", ev => {
  const i = ev.target;
  if (!i.dataset.stars) return;
  const x = toRate(i.dataset.stars);
  entryOf(x).rating[i.dataset.what] = +i.value;
  i.previousElementSibling.style.width = i.value * 10 + "%"; i.previousElementSibling.dataset.l = i.value * 10;
  i.setAttribute("aria-valuetext", ratingText(+i.value));
  diaries[x.toward]?.typed?.(x);
});
page.addEventListener("submit", async ev => {
  const f = ev.target, what = f.dataset.link;
  if (!what) return;
  ev.preventDefault();
  const b = f.querySelector("button"), m = f.querySelector("[role=alert]");
  b.disabled = true; b.textContent = T("Checking"); m.textContent = "";
  try {
    receive(await api("link", {what, value: f.value.value}));
    f.reset(); document.activeElement?.blur(); link = null;
    tell(T`${diaries[what].name} connected`); draw(); load();
  } catch (x) { if (x.login) return signIn(); m.textContent = x.said ? x.message : T("The server is not responding, try again."); b.disabled = false; b.textContent = T("Connect"); }
});
page.addEventListener("click", async ev => {
  const a = ev.target.closest("[data-letter]");
  if (a) { // the link opens the app; on return, the page offers to say it is done
    const x = toRate(a.dataset.letter);
    if (x.details) return;
    fetch("api/rate", {method: "POST", keepalive: true, headers: {"Content-Type": "application/json"}, body: JSON.stringify({key: x.key, what: "open"})}).catch(() => {});
    return setTimeout(() => { x.open = true; draw(); }, 600);
  }
  const b = ev.target.closest("button");
  if (!b) return;
  if (b.dataset.open) { document.querySelector("[data-link]")?.reset(); document.activeElement?.blur(); link = link === b.dataset.open ? null : b.dataset.open; draw(); return $("[data-link] input")?.focus(); }
  if (b.dataset.direct) return linkAccount({what: b.dataset.direct, value: "yes"}, T`${diaries[b.dataset.direct].name} connected`);
  if (b.dataset.unlink) { const k = diaries[b.dataset.unlink]; return confirm(k.question) && linkAccount({what: b.dataset.unlink, value: ""}, T`${k.name} removed`); }
  if (b.id === "reminder") return linkAccount({what: "reminder", on: !D.me.tracking.reminder});
  if (b.dataset.rateHere) { const k = b.dataset.rateHere; rateHere = rateHere === k ? null : k; return draw(); }
  if (b.dataset.rateOnly) return rateOnly(b.dataset.rateOnly);
  if (b.dataset.enter) { const s = entryOf(toRate(b.dataset.key)); s[b.dataset.enter] = !s[b.dataset.enter]; return draw(); }
  if (!b.dataset.rate) return;
  const what = b.dataset.rate, key = b.dataset.key, k = "rate:" + key, x = D.rate.find(y => y.key === key);
  if (pending.has(k)) return;
  pending.add(k); draw();
  try { receive(await api("rate", {key, what, ...(what === "refract" ? {ratings: entryOf(x).rating} : {})})); if (what === "refract") tell(T`“${x.title}” logged in Refract`); }
  catch (y) { if (y.login) { pending.delete(k); return signIn(); } tell(y.said ? y.message : T("That didn't go through, try again.")); load(); }
  pending.delete(k); if ($(".tabs")) draw();
});
