"use strict";
// Searching for a film, a show or a book. Shares the tools of app.js, loaded just after.
let query = "", waiting = 0;
// ---------- search: one kind at a time
const GENRES = {movie: [T("Film"), T("Film title")], tv: [T("Show"), T("Show title")], book: [T("Book"), T("Title or author")]};
let searchKind = "movie";
try { if (GENRES[localStorage.search]) searchKind = localStorage.search; } catch {}
const found = new Map(), searchKey = () => searchKind + ":" + query;
const STATES = {available: ["ok", T("Already here")], partial: ["ok", T("Partly available")], request: ["soft", T("Asked for")]};
const titleCard = x => { const [c, t] = STATES[x.state] || ["soft", x.year || T("Not here yet")];
  return `<a class="poster" href="#details/${x.kind}/${x.tmdb}">${x.poster ? `<img src="https://image.tmdb.org/t/p/w342${e(x.poster)}" alt="" loading="lazy">` : `<span class="empty"></span>`}<span class="t">${e(x.title)}</span><span class="${c}">${e(t)}</span></a>`; };
function searchView() {
  const genres = Object.entries(GENRES).filter(([k]) => k !== "book" || D.modules?.books);
  if (D.modules && !genres.some(([k]) => k === searchKind)) searchKind = "movie";
  return `<header><h1>${T`Search`}</h1></header><div class="query"><div class="entry"><label for="field">${svg('<circle cx="11" cy="11" r="6.500"/><path d="M16 16l4.500 4.500"/>', 22)}</label><input id="field" type="search" enterkeyhint="search" autocomplete="off" autocorrect="off" spellcheck="false" placeholder="${GENRES[searchKind][1]}" aria-label="${GENRES[searchKind][1]}" value="${e(query)}"><button id="clear" aria-label="${T`Clear`}">${svg('<path d="M7 7l10 10M17 7L7 17"/>', 20)}</button></div>
    <div class="segmented sliding n${genres.length}" id="types" role="group" aria-label="${T`What to search for`}">${genres.map(([k, [t]]) => `<button id="kind-${k}" data-kind="${k}" aria-pressed="${k === searchKind}">${t}</button>`).join("")}</div></div>
    <div id="found" class="narrow" aria-live="polite">${query ? results() : ""}</div>`;
}
function results() {
  const r = found.get(searchKey());
  if (query.length < 2) return "";
  if (!r) return `<p class="soft">${T`Searching…`}</p>`;
  if (r.error) return `<p class="trouble">${e(r.error)}</p>`;
  if (r.books) return r.books.length + r.items.length ? `<div class="wall">${r.books.map(b => bookCard(b, T("Already here"))).join("")}${r.items.map(b => bookCard(b)).join("")}</div>` : `<p class="soft">${T`Nothing found. Try a single word from the title, or the author's name.`}</p>`;
  return r.titles.length ? `<div class="wall">${r.titles.map(titleCard).join("")}</div>` : `<p class="soft">${T`Nothing found. Try fewer words, or the original title.`}</p>`;
}
function launch(timeout) {
  clearTimeout(waiting);
  if (query.length < 2) return;
  waiting = setTimeout(async () => {
    const key = searchKey(), q = encodeURIComponent(query); let r;
    try { r = await api(searchKind === "book" ? `books?q=${q}` : `search?kind=${searchKind}&q=${q}`); }
    catch (x) { if (x.login) return signIn(); if (found.get(key)?.error === undefined && found.has(key)) return; r = {error: x.said ? x.message : T("Search is not responding, try again.")}; }
    found.set(key, r);
    if (key === searchKey() && tab() === "search") draw();
  }, timeout);
}
document.addEventListener("input", ev => {
  if (ev.target.id !== "field") return;
  query = ev.target.value.trim(); draw(); launch(400);
});
// changing kind or clearing while typing does not close the keyboard
page.addEventListener("mousedown", ev => { if (document.activeElement?.id === "field" && ev.target.closest(".query button")) ev.preventDefault(); });
page.addEventListener("click", ev => { if (!ev.target.closest("#clear")) return; const c = $("#field"); c.value = ""; c.dispatchEvent(new Event("input", {bubbles: true})); c.focus(); });
document.addEventListener("keydown", ev => { if (ev.target.id === "field" && ev.key === "Enter") ev.target.blur(); });

page.addEventListener("click", ev => {
  const b = ev.target.closest("[data-kind]");
  if (!b) return;
  searchKind = b.dataset.kind;
  try { localStorage.search = searchKind; } catch {}
  draw(); launch(0);
});
