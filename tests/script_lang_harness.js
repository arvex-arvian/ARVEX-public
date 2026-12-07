// Runs web/script-lang.js (#75) in node and prints the results as JSON. Used by tests/test_face_sinhala_js.py;
// usage: node script_lang_harness.js <path to web/script-lang.js>
"use strict";
const lang = require(process.argv[2]);

class El {  // just what markLang and setText touch
  constructor(text = "") { this.textContent = text; this.attrs = {}; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
}

const samples = {
  greeting: "ආයුබෝවන්, ඔබට කොහොමද?",
  country: "ශ්‍රී ලංකාව",  // ශ + ් + ZWJ + ර + ී: the conjunct the ticket names
  mixed: "Chrome එක open කරන්න",
  firstLetter: "඀",
  lastLetter: "෿",
  english: "Open Chrome, please",
  tamil: "வணக்கம்",  // the next script down (U+0B80..): not Sinhala
  malayalam: "ൿ",  // the code point just below the Sinhala block
  empty: "",
};
const out = { has: {} };
for (const [name, text] of Object.entries(samples)) out.has[name] = lang.hasSinhala(text);
out.notText = [null, undefined, 42, {}, ["ශ්‍රී"]].map((x) => lang.hasSinhala(x));

// markLang: set on Sinhala, removed on English and on empty, and no throw without an element.
const el = new El(samples.mixed);
lang.markLang(el);
out.markMixed = el.attrs.lang || null;
el.textContent = samples.english;
lang.markLang(el);
out.markEnglish = "lang" in el.attrs;
el.textContent = samples.greeting;
lang.markLang(el);
el.textContent = "";
lang.markLang(el);
out.markEmpty = "lang" in el.attrs;
out.noElement = [lang.markLang(null), lang.setText(null, "x"), lang.setText(undefined, "x")];

// setText: the text goes in as text and the attribute follows it, both ways.
const line = new El();
lang.setText(line, samples.country);
out.setSinhala = { text: line.textContent, lang: line.attrs.lang || null };
lang.setText(line, samples.english);
out.setEnglish = { text: line.textContent, lang: line.attrs.lang || null };
lang.setText(line, samples.greeting);
lang.setText(line, "");
out.setCleared = { text: line.textContent, lang: line.attrs.lang || null };

process.stdout.write(JSON.stringify(out) + "\n");
