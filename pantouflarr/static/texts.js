"use strict";
// The language of the page. Texts are written in English in the code; language.js, prepared by the server, gives LANGUAGE and their translation (WORDS, empty in English).
// T`${n} titles` looks for "{0} titles", T("Back") looks for "Back". A text without a translation stays in English.
const LOCALE = {fr: "fr-FR", en: "en-GB"}[LANGUAGE];
const T = (s, ...v) => { const k = typeof s === "string" ? s : s.reduce((a, x, i) => `${a}{${i - 1}}${x}`), r = WORDS[k] ?? k; return v.length ? r.replace(/\{(\d)\}/g, (_, i) => v[i]) : r; };
// the translations of an extension; no effect if the app is in another language
const addWords = (language, texts) => { if (language === LANGUAGE) Object.assign(WORDS, texts); };
// 0 titles in English, but 0 titre in French
const isPlural = n => LANGUAGE === "fr" ? n > 1 : n !== 1;
const plural = (n, word) => `${n} ${T(isPlural(n) ? word + "s" : word)}`;
const percent = n => T`${n}%`;
const capitalize = t => t.replace(/^./, c => c.toUpperCase());
// a book in the other language than the app's: say so
const inOtherLanguage = en => en === (LANGUAGE === "en") ? "" : en ? T("in English") : T("in French");
