"use strict";
// La langue de la page. Les textes sont écrits en français dans le code ; langue.js, préparé par le serveur, donne LANGUE et leur traduction (MOTS, vide en français).
// T`${n} titres` cherche « {0} titres », T("Retour") cherche « Retour ». Un texte sans traduction reste en français.
const LOCALE = {fr: "fr-FR", en: "en-GB"}[LANGUE];
const T = (s, ...v) => { const k = typeof s === "string" ? s : s.reduce((a, x, i) => `${a}{${i - 1}}${x}`), r = MOTS[k] ?? k; return v.length ? r.replace(/\{(\d)\}/g, (_, i) => v[i]) : r; };
// les traductions d'une extension ; sans effet si l'app est dans une autre langue
const ajouterMots = (langue, textes) => { if (langue === LANGUE) Object.assign(MOTS, textes); };
// 0 titre, 2 titres ; mais 0 titles en anglais
const auPluriel = n => LANGUE === "fr" ? n > 1 : n !== 1;
const pluriel = (n, mot) => `${n} ${T(auPluriel(n) ? mot + "s" : mot)}`;
const pourCent = n => T`${n} %`;
const majuscule = t => t.replace(/^./, c => c.toUpperCase());
// un livre dans l'autre langue que celle de l'app : on le dit
const enAutreLangue = en => en === (LANGUE === "en") ? "" : en ? T("en anglais") : T("en français");
