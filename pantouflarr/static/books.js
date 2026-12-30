"use strict";
// The page and actions of a book. Shares the tools of app.js, loaded just after.
const currentBook = () => { const m = location.hash.match(/^#book\/(b|i)\/([a-z]?\d+)$/); return m && {q: `${m[1]}=${m[2]}`, [m[1]]: m[2], key: `book/${m[2]}`}; };
const L = {}, A = {}, languageOf = {}, reviewsOpen = new Set();
let autoSend = false;
try { autoSend = localStorage.bookAuto === "1"; } catch {}
const UNDERWAY = ["search", "downloading", "import"];
const underway = () => !!D.books?.requests.some(d => UNDERWAY.includes(d.raw));
const myEreader = l => ({kindle: T("my Kindle"), kobo: T("my Kobo")})[l] || "";
const cover = b => b.img ? `<img src="${e(b.img)}" alt="" loading="lazy">` : `<span class="empty"></span>`;
const bookCard = (b, more) => `<a class="poster" href="${e(b.link)}">${cover(b)}<span class="t">${e(b.t)}</span><span class="${more ? "ok" : "soft"}">${e(more || b.a)}</span></a>`;
const bookRail = l => `<div class="rail">${l.map(b => bookCard(b)).join("")}</div>`;
const latestBooks = () => block(T("Latest books"), D.books, T("The library"), d => d.books.length ? bookRail(d.books) : `<p class="soft">${T`No books yet.`}</p>`);
const button = (id, text, data, full) => { const o = pending.has(id); return `<button class="button ${full ? "full" : ""}" id="${id}" ${data} ${o ? "disabled" : ""}>${o ? T("Sending") : text}</button>`; };

const bookRequest = x => `<li><a class="row" href="${e(x.link)}">${x.poster ? `<img src="${e(x.poster)}" alt="" loading="lazy">` : `<span class="blank"></span>`}<span class="m"><span class="t">${e(x.title)}</span><span class="soft small">${e([T("Book"), isAdmin() && x.who, inOtherLanguage(x.en), day(x.at)].filter(Boolean).join(", "))}</span></span>${x.kind === "waiting" ? "" : `<span class="d ${x.kind === "neutral" ? "" : x.kind}">${e(x.state)}</span>`}</a>${
  x.kind === "waiting" ? `<div class="choices">${button(`yes-${x.id}`, T("Approve"), `data-dl="${x.id}" data-what="accept"`, true)}${button(`no-${x.id}`, T("Decline"), `data-dl="${x.id}" data-what="refuse"`)}</div>` : ""}</li>`;
function bookView() {
  const q = currentBook(), f = L[q.key], a = A[q.key];
  const back = backButton(), admin = isAdmin();
  if (!f || f.error) return `${back}<header><h1>${f ? T("Page unavailable") : T("Loading")}</h1>${f ? `<p class="soft">${e(f.error)}</p>` : ""}</header>`;
  const mine = myEreader(f.ereader), sendable = (mine || D.modules?.kindle) && f.own && f.f.some(x => x === "EPUB" || (f.ereader === "kobo" ? x !== "PDF" : x === "PDF")), canRequest = D.modules?.book_requests;
  // someone else's failed request does not prevent making one's own
  const d = f.own || f.request?.kind === "trouble" && !f.request.number ? null : f.request, failed = d?.kind === "trouble", language = languageOf[q.key] || (f.en ? "en" : "fr");
  let actions = "", options = "";
  if (f.own) actions = (!sendable ? "" : mine ? button("send", f.me ? T`Send again to ${mine}` : T`Send to ${mine}`, "", !f.me) : `<a class="button" href="#profile">${T`Connect my Kindle`}</a>`) + (f.f.includes("EPUB") ? `<a class="button ${sendable && mine && !f.me ? "" : "full"}" ${f.read ? `href="${e(f.read)}">${T("Read here")}` : `href="epub/${f.id}" download>${T("Open the EPUB")}`}</a>` : "");
  else if (d && !failed) actions = d.kind === "waiting" ? button(`yes-${d.id}`, T("Approve"), `data-dl="${d.id}" data-what="accept"`, true) + button(`no-${d.id}`, T("Decline"), `data-dl="${d.id}" data-what="refuse"`) : `<span class="button fixed">${e(d.state)}</span>`;
  else if (failed) actions = (d.en && LANGUAGE === "fr" ? button(`fr-${d.id}`, T("Get it in French"), `data-dl="${d.id}" data-what="french"`, true) : "") + button(`re-${d.id}`, T("Try again"), `data-dl="${d.id}" data-what="retry"`, !d.en || LANGUAGE !== "fr");
  else if (canRequest) {
    actions = button("ask", language === "en" ? T("Request in English") : T("Request in French"), "", true);
    options = `<div class="chips" role="group" aria-label="${T`Book language`}">${[["fr", capitalize(T("French"))], ["en", capitalize(T("English"))]].map(([k, t]) => `<button class="chip" id="language-${k}" data-language="${k}" aria-pressed="${k === language}">${t}</button>`).join("")}</div>` +
      (mine ? `<button class="row choose column" id="auto" aria-pressed="${autoSend}"><span class="m">${T`Send it to ${mine} as soon as it arrives`}</span><span class="checkbox" aria-hidden="true">${autoSend ? svg('<path d="M5 12l5 5 9-10"/>', 18) : ""}</span></button>` : "");
  }
  // reviews
  const read = a?.reviews || [], shown = reviewsOpen.has(q.key) ? read : read.slice(0, 3);
  const reviews = `<section>${h2(T("Reader reviews"))}${!a ? `<p class="soft">${T`Loading reviews`}</p>` : a.rating ? `<div class="ratings"><div><span class="nb">${a.rating.toLocaleString(LOCALE, {minimumFractionDigits: 1, maximumFractionDigits: 1})}<small> / 5</small></span><span class="soft small">${isPlural(a.nb) ? T`${a.nb.toLocaleString(LOCALE)} ratings on Apple Books` : T`${a.nb} rating on Apple Books`}</span></div></div>` : `<p class="soft">${a.error ? T("Reviews are not responding right now.") : T("No reviews on Apple Books yet.")}</p>`}${
    shown.map(x => `<article class="reviews"><strong>${e(x.t)}</strong><span class="soft small">${T`${x.n} out of 5`}</span><p>${e(x.d)}</p></article>`).join("")}${read.length > shown.length ? `<button class="button" id="reviews">${read.length - shown.length > 1 ? T`Show ${read.length - shown.length} more reviews` : T("Show the other review")}</button>` : ""}
    <div class="actions">${f.babelio && LANGUAGE === "fr" ? `<a class="button" href="${e(f.babelio)}">${T`Babelio`}</a>` : ""}<a class="button" href="https://www.amazon.${LANGUAGE === "fr" ? "fr" : "com"}/s?i=digital-text&amp;k=${encodeURIComponent(`${f.t} ${f.a.split(",")[0]}`)}" rel="noreferrer">${T`Kindle on Amazon`}</a></div></section>`;
  const rank = (who, under, ends, kind = "") => `<li><div class="row"><span class="m"><span class="t">${e(who)}</span>${under ? `<span class="soft small r">${e(under)}</span>` : ""}</span><span class="d ${kind}">${e(ends)}</span></div></li>`;
  const received = f.own && (admin && (D.modules?.kindle || mine) || f.received.length) ? `<section>${h2(admin ? T("Who got it on their e-reader") : T("Sent to your e-reader"))}${f.received.length ? rows(f.received.map(x => rank(x.who, "", day(x.at), "soft"))) : `<p class="soft">${T`Nobody yet.`}</p>`}</section>` : "";
  const requests = !f.requests.length && !(admin && canRequest) ? "" : `<section>${h2(admin ? T("Who requested it") : T("Your request"))}${f.requests.length ? rows(f.requests.map(x => rank(x.who, capitalize([day(x.at), inOtherLanguage(x.en), x.msg].filter(Boolean).join(", ")), x.state, x.kind === "neutral" || x.kind === "waiting" ? "" : x.kind))) : `<p class="soft">${T`No requests.`}</p>`}</section>`;
  // the next volume
  let next = "";
  if (f.next) { const s = f.next, sd = s.request && s.request.raw !== "ready" && !s.item.own ? s.request : null;
    next = `<section>${h2(T("Next in the series"))}<a class="row" href="${e(s.item.link)}">${s.item.img ? `<img src="${e(s.item.img)}" alt="" loading="lazy">` : `<span class="blank"></span>`}<span class="m"><span class="t">${e(s.t)}</span><span class="soft small">${T`${e(s.name)}, book ${s.n}`}</span></span>${s.item.own ? `<span class="d ok">${T`Already here`}</span>` : sd ? `<span class="d ${sd.kind === "trouble" ? "trouble" : ""}">${e(sd.state)}</span>` : ""}</a>${s.item.own || sd || !canRequest ? "" : button("next", T`Request book ${s.n}`, "")}</section>`; }
  const info = (k, t) => t ? `<div><dt class="soft">${k}</dt><dd>${e(t)}</dd></div>` : "";
  const infos = `<section>${h2(T("Details"))}<dl>${info(T("Author"), f.a)}${info(T("Series"), f.s && f.n ? T`${f.s}, book ${f.n}` : f.s)}${info(T("Genre"), f.g && T(f.g))}${info(T("Language"), f.en ? capitalize(T("English")) : capitalize(T("French")))}${f.own ? info(T("File"), f.f.join(", ")) + info(T("Added"), day(f.at)) : ""}</dl>${f.own && canRequest ? button("other", f.en ? T("Request it in French") : T("Request it in English"), "") : ""}</section>`;
  return `${back}<div class="details book-page"><div class="banner"><div class="who book">${f.img ? `<img src="${e(f.img)}" alt="">` : ""}<div><h1>${e(f.t)}</h1><p class="soft">${e(f.a)}<br>${e([f.g && T(f.g), f.own ? inOtherLanguage(f.en) : ""].filter(Boolean).join(", "))}</p></div></div></div>
    ${options}<div class="actions">${actions}</div>
    <div class="two"><div>${received}${requests}${next}${reviews}</div><div>${f.d ? `<section class="tot">${h2(T("Overview"))}<p class="paragraphs">${e(f.d)}</p></section>` : ""}${infos}</div></div>${f.neighbors.items.length ? `<section>${h2(e(f.neighbors.title))}${bookRail(f.neighbors.items)}</section>` : ""}</div>`;
}
async function loadBook(only) {
  const q = currentBook();
  if (!q) return;
  const read = async (what, where) => { try { where[q.key] = await api(`${what}?${q.q}`); } catch (x) { if (x.login) return signIn(); if (!where[q.key]) where[q.key] = {error: x.said ? x.message : T("The server is not responding, try again.")}; } if (currentBook()?.key === q.key) draw(); };
  await Promise.all([read("book", L), only || A[q.key] && !A[q.key].error ? null : read("book/reviews", A)]);
}
async function bookAction(id, action, body, ok) {
  if (pending.has(id)) return;
  pending.add(id); draw();
  try { const d = await api("book/" + action, body); if (d.books) D.books = d.books; tell(d.waiting ? T("Request sent, awaiting approval") : ok); }
  catch (x) { if (x.login) return signIn(); tell(x.said ? x.message : T("That didn't go through, try again.")); }
  finally { pending.delete(id); }
  await loadBook(true); draw(); load();
}
page.addEventListener("click", ev => {
  const b = ev.target.closest("button");
  if (!b) return;
  const q = currentBook(), f = q && L[q.key];
  if (b.dataset.dl) {
    const id = +b.dataset.dl, what = b.dataset.what, x = D.books?.requests.find(d => d.id === id), t = x ? T`“${x.title}”` : T("Book");
    if (what === "refuse" && !confirm(x ? T`Decline ${t}, requested by ${x.who}?` : T`Decline ${t}?`)) return;
    return bookAction(b.id, "request", {id, what}, {accept: T`${t} approved`, refuse: T`${t} declined`, retry: T`${t}: new search started`, french: T`${t}: search in French started`}[what]);
  }
  if (!f || f.error) return;
  const target = f.own ? {b: String(f.id)} : {i: String(f.id)}, auto = autoSend && !!myEreader(f.ereader);
  if (b.dataset.language) { languageOf[q.key] = b.dataset.language; return draw(); }
  if (b.id === "auto") { autoSend = !autoSend; try { localStorage.bookAuto = autoSend ? "1" : "0"; } catch {} return draw(); }
  if (b.id === "reviews") { reviewsOpen.add(q.key); return draw(); }
  if (b.id === "send") return bookAction("send", "send", {b: String(f.id)}, f.ereader === "kobo" ? T`“${f.t}” is waiting on your Kobo` : T`“${f.t}” is on its way to your Kindle`);
  if (b.id === "ask") return bookAction("ask", "ask", {...target, auto, language: languageOf[q.key] || (f.en ? "en" : "fr")}, T`“${f.t}” requested, the search has started`);
  if (b.id === "other") return bookAction("other", "ask", {...target, auto: false, language: f.en ? "fr" : "en"}, f.en ? T`“${f.t}” requested in French` : T`“${f.t}” requested in English`);
  if (b.id === "next") return bookAction("next", "ask", {i: String(f.next.item.id), auto: false, language: f.next.en ? "en" : "fr"}, T`“${f.next.t}” requested, the search has started`);
});

// ---------- the Kindle address, in the profile
let kindleOpen = false;
function kindleView() {
  const m = D.me;
  if (!D.modules?.kindle) return "";
  return `<section class="narrow tight">${h2("Kindle")}${m.kindle ? `<div class="row"><span class="m"><span class="t">${e(m.kindle)}</span><span class="soft small r">${T`Books are sent there by email`}</span></span><button class="button short" id="forget-kindle">${T`Remove`}</button></div>`
    : kindleOpen ? `<form class="entries" id="set-kindle" data-entry><label>${T`Your Kindle address`}<input name="mail" type="email" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false" placeholder="${T("name@kindle.com")}" required></label>
      <p class="soft small">${T`You can find it in the Kindle app or on Amazon, in the settings for sending documents. In the same place, allow the sender`} <b>${e(m.sender)}</b>${T`, otherwise Amazon refuses the books.`}</p><button class="button full">${T`Save`}</button><p class="trouble" role="alert"></p></form>`
    : `<p class="soft">${T`To get books straight on your e-reader.`}</p><button class="button" id="open-kindle">${T`Connect my Kindle`}</button>`}</section>`;
}
page.addEventListener("submit", async ev => {
  if (ev.target.id !== "set-kindle") return;
  ev.preventDefault();
  const f = ev.target, b = f.querySelector("button"), m = f.querySelector("[role=alert]");
  b.disabled = true; m.textContent = "";
  try { D.me = (await api("kindle", {mail: f.mail.value})).me; f.reset(); document.activeElement?.blur(); kindleOpen = false; tell(T("Kindle saved")); draw(); }
  catch (x) { if (x.login) return signIn(); m.textContent = x.said ? x.message : T("The server is not responding, try again."); b.disabled = false; }
});
page.addEventListener("click", async ev => {
  const b = ev.target.closest("button");
  if (b?.id === "open-kindle") { kindleOpen = true; draw(); return $("#set-kindle input").focus(); }
  if (b?.id !== "forget-kindle" || !confirm(T("Remove your Kindle address?"))) return;
  try { D.me = (await api("kindle", {mail: ""})).me; tell(T("Address removed")); draw(); }
  catch (x) { x.login ? signIn() : tell(T("That didn't go through, try again.")); }
});
