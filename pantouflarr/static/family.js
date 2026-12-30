"use strict";
// The profile (button at the top right), the Family tab and signing up by invitation. Shares the tools of app.js.
const isAdmin = () => D.me?.admin === true;
const myTabs = () => Object.keys(TABS).filter(k => k === "family" ? isAdmin() : extensionTab(k) ? extensionTab(k).shown?.() ?? true : k !== "transfers" || isAdmin() && D.modules?.transfers);
const isDetail = o => ["details", "book", "profile", "rate"].includes(o);
const profileButton = () => D.me ? `<a class="profile" href="#profile" aria-label="${T`Your profile and settings`}">${e([...D.me.name][0].toUpperCase())}</a>` : "";
const backButton = () => `<button class="back glass" data-back>${svg('<path d="M15 5l-7 7 7 7"/>')}<span>${T`Back`}</span></button>`;

// ---------- profile
let passwordOpen = false;
function profileView() {
  const m = D.me;
  if (!m) return `${backButton()}<header><h1>${T`Profile`}</h1><p class="soft">${T`Loading`}</p></header>`;
  const password = m.admin ? "" : `<section class="narrow">${h2(T("Password"))}${passwordOpen ? `<form class="entries" id="change-password" data-entry><input type="text" name="name" value="${e(m.name)}" autocomplete="username" hidden>
    <label>${T`Current password`}<input name="current" type="password" autocomplete="current-password" required></label>
    <label>${T`New password`}<input name="new" type="password" autocomplete="new-password" minlength="8" required></label>
    <p class="soft small">${T`At least 8 characters. You will have to enter it again in Jellyfin and in your TV apps.`}</p>
    <button class="button full">${T`Change`}</button><p class="trouble" role="alert"></p></form>` : `<button class="button" id="open-password">${T`Change my password`}</button>`}</section>`;
  return `${backButton()}<header><h1>${e(m.name)}</h1><p class="soft">${m.admin ? T("Administrator") : T("The same name and password as in Jellyfin")}</p></header>${accountsView()}${kindleView()}${notificationsView()}${themesView()}${extensionsAt("profile")}${password}<p class="soft small narrow">${T`Titles and images provided by TMDB${D.modules?.books ? T(", books by Apple Books") : ""}. Pantouflarr uses the TMDB API but is not endorsed or certified by TMDB.`}</p><button class="foot" data-sign-out>${T`Sign out`}</button>`;
}

// family
let autoInvite = true;
const readableCode = c => c.replace(/(.{4})(?=.)/g, "$1-");
const invitationLink = c => `${location.origin}${location.pathname}#invitation/${readableCode(c)}`;
const days = ends => { const n = Math.ceil((ends - Date.now() / 1000) / 86400); return n > 1 ? T`Valid for ${n} more days` : T("Last day"); };
function familyView() {
  const f = D.family;
  const title = D.modules?.storage ? "" : `<header><h1>${T`Family`}</h1>${f ? `<p class="soft">${plural(f.members.length, "account")}</p>` : ""}</header>`;
  if (!f) return `${title}<p class="soft">${f === null ? T("Jellyfin is not responding right now.") : T("Loading")}</p>`;
  const o = pending.has("family") ? "disabled" : "";
  const invitations = f.invitations.map(i => `<li><div class="row"><span class="m"><span class="t code">${readableCode(i.code)}</span><span class="soft small r">${days(i.ends)}${i.auto ? "" : T(", requests need approval")}</span></span></div><div class="choices next"><button class="button" data-share="${i.code}">${T`Send`}</button><button class="button" data-cancel="${i.code}" ${o}>${T`Cancel`}</button></div></li>`);
  const members = f.members.map(m => { const key = "member:" + m.id, open = unfolded.has(key), under = m.admin ? T("Administrator") : [m.disabled ? T("Disabled") : m.seen ? T`Last seen ${day(m.seen)}` : T("Never signed in"), !m.seerr ? T("not linked to requests") : m.auto ? "" : T("requests need approval"), ...(m.said || [])].filter(Boolean).join(", ");
    const text = `<span class="t">${e(m.name)}${m.admin ? "" : svg(open ? '<path d="M6 15l6-6 6 6"/>' : '<path d="M6 9l6 6 6-6"/>', 14)}</span><span class="soft small r">${e(under)}</span>`;
    const b = (what, t, more = "") => `<button class="button" id="${what}-${e(m.id)}" data-member="${e(m.id)}" data-make="${what}" ${more} ${o}>${t}</button>`;
    return `<li><div class="row">${m.admin ? `<span class="m">${text}</span>` : `<button class="m unfold" data-unfold="${e(key)}" aria-expanded="${open}">${text}</button>`}</div>${open && !m.admin ? `<div class="choices next">${
      b("auto", m.auto ? T("Approve their requests myself") : T("Accept their requests automatically"), `data-on="${m.auto ? "" : 1}"`)}${b("password", T("New password"))}${(m.more || []).map(x => x.link ? `<a class="button" href="${e(x.link)}">${e(x.text)}</a>` : b(x.what, e(x.text), `data-on="${x.on ? 1 : ""}"`)).join("")}${b("delete", T("Delete the account"))}</div>` : ""}</li>`; });
  return `${title}<section class="narrow tight">${h2(T("Invite"))}<p class="soft">${T`The code works once, for 7 days. The person picks a name and a password, and their ${asList(f.accounts)} accounts are created.`}</p>
    <button class="row choose" id="auto-invite" aria-pressed="${autoInvite}"><span class="m">${T`Accept their requests automatically`}</span><span class="checkbox" aria-hidden="true">${autoInvite ? svg('<path d="M5 12l5 5 9-10"/>', 18) : ""}</span></button>
    <button class="button full" id="invite" ${o}>${T`Create an invitation`}</button>${invitations.length ? rows(invitations) : ""}</section>
    <section class="narrow tight">${h2(T("Members"))}${f.mute ? outage("Seerr") : ""}${rows(members)}<button class="button" id="create" ${o}>${T`Create an account myself`}</button></section>${extensionsAt("family")}`;
}
async function familyAction(body, ok) {
  if (pending.has("family")) return;
  pending.add("family"); draw();
  try { const d = await api("family", body); if (d.family) D.family = d.family; if (ok) tell(ok); return d; }
  catch (x) { if (x.login) { pending.delete("family"); signIn(); return; } tell(x.said ? x.message : T("That didn't go through, try again.")); }
  finally { pending.delete("family"); if ($(".tabs")) draw(); }
}
async function share(code) {
  const url = invitationLink(code), text = T`Here is your invitation to watch and request films${D.modules?.books ? T(", shows and books") : T(" and shows")}. Code: ${readableCode(code)}`;
  if (navigator.share) try { return await navigator.share({text, url}); } catch (x) { if (x.name === "AbortError") return; }
  try { await navigator.clipboard.writeText(`${text}\n${url}`); tell(T("Invitation copied")); } catch { prompt(T("Copy this link:"), url); }
}
// easy to dictate: three pieces without an ambiguous letter
const newPassword = () => { const a = "abcdefghjkmnpqrstuvwxyz23456789", r = crypto.getRandomValues(new Uint32Array(12)); return [...r].map(n => a[n % a.length]).join("").replace(/(.{4})(?=.)/g, "$1-"); };
async function memberAction(b) {
  const m = D.family.members.find(x => x.id === b.dataset.member), what = b.dataset.make, on = !!b.dataset.on;
  if (!m) return;
  if (what === "password") {
    const password = prompt(T`New password for ${m.name}, write it down before confirming. Their devices will have to sign in again.`, newPassword());
    return password && familyAction({what, id: m.id, password}, T`Password changed for ${m.name}`);
  }
  const more = (m.more || []).find(x => x.what === what);
  if (more) return (!more.question || confirm(more.question)) && familyAction({what, id: m.id, on}, more.done);
  if (what === "delete" && !confirm(T`Delete ${m.name}'s account?\n\nTheir ${asList(D.family.accounts)} accounts disappear, along with their requests and everything this account has watched.`)) return;
  return familyAction({what, id: m.id, on}, {auto: on ? T`Requests from ${m.name} now go through on their own` : T`Requests from ${m.name} will wait for your approval`, delete: T`${m.name}'s account has been deleted`}[what]);
}

// ---------- signing up
const codeInvite = () => location.hash.match(/^#invitation(?:\/([\w-]*))?$/);
function signUp() {
  page.innerHTML = `<main><form class="gate"><header><h1>${T`Welcome`}</h1><p class="soft">${T`Create your account to watch and request films and shows.`}</p></header>
    <label>${T`Invitation code`}<input name="code" autocomplete="off" autocapitalize="characters" autocorrect="off" spellcheck="false" value="${e(codeInvite()?.[1] || "")}" required></label>
    <label>${T`First name`}<input name="name" autocomplete="username" autocorrect="off" spellcheck="false" maxlength="32" required></label>
    <label>${T`Password`}<input name="password" type="password" autocomplete="new-password" minlength="8" required></label>
    <p class="soft small">${T`At least 8 characters. Your name and this password will also work in Jellyfin.`}</p>
    <button class="button full">${T`Create my account`}</button><p class="trouble" role="alert"></p><a class="link" href="#home">${T`I already have an account`}</a></form></main>`;
  const f = $("form.gate"), m = f.querySelector("[role=alert]"), b = f.querySelector("button");
  if (f.code.value) api("invitation", {code: f.code.value}).then(() => f.name.focus(), x => { m.textContent = x.said ? x.message : ""; });
  f.onsubmit = async ev => {
    ev.preventDefault();
    b.disabled = true; b.textContent = T("Creating the account"); m.textContent = "";
    try { await api("signup", {code: f.code.value, name: f.name.value, password: f.password.value}); history.replaceState(null, "", "#home"); from = "home"; signedIn(); tell(T("Your account is ready")); }
    catch (x) { m.textContent = x.said ? x.message : T("The server is not responding, try again."); b.disabled = false; b.textContent = T("Create my account"); }
  };
}

page.addEventListener("submit", async ev => {
  if (ev.target.id !== "change-password") return;
  ev.preventDefault();
  const f = ev.target, b = f.querySelector("button"), m = f.querySelector("[role=alert]");
  b.disabled = true; m.textContent = "";
  try { await api("password", {current: f.current.value, new: f.new.value}); f.reset(); document.activeElement?.blur(); passwordOpen = false; tell(T("Password changed")); draw(); }
  catch (x) { if (x.login) return signIn(); m.textContent = x.said ? x.message : T("The server is not responding, try again."); b.disabled = false; }
});
page.addEventListener("click", ev => {
  const b = ev.target.closest("button");
  if (!b) return;
  if (b.id === "open-password") { passwordOpen = true; draw(); return $("#change-password [name=current]").focus(); }
  if (b.id === "auto-invite") { autoInvite = !autoInvite; return draw(); }
  if (b.id === "invite") return familyAction({what: "invite", auto: autoInvite}).then(d => d?.code && tell(T("Invitation created, tap Send")));
  if (b.dataset.share) return share(b.dataset.share);
  if (b.dataset.cancel) return familyAction({what: "cancel", code: b.dataset.cancel}, T("Invitation cancelled"));
  if (b.dataset.make) return memberAction(b);
  if (b.id === "create") {
    const name = prompt(T("Name of the new member"))?.trim(); if (!name) return;
    const password = prompt(T`Password for ${name}, write it down before confirming`, newPassword());
    return password && familyAction({what: "create", name, password}).then(d => d && tell(d.missing || T`${name}'s account has been created`));
  }
});
