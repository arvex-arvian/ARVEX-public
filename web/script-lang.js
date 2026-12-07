/* Sinhala on the face (#75): text with Sinhala letters gets lang="si" on its element, so web/style-sinhala.css can
   drop the wide letter-spacing and uppercase that break vowel signs and conjuncts, and give the marks room.
   Detection is by content, not by a setting, so mixed Sinhala and English lines are caught too.
   Plain functions, so a test can run them in node (tests/script_lang_harness.js). */
(function () {
  "use strict";

  const SINHALA = /[඀-෿]/;  // the Sinhala Unicode block

  /** True if `text` holds at least one Sinhala character. Safe for empty, null and non-strings. */
  function hasSinhala(text) {
    return typeof text === "string" && SINHALA.test(text);
  }

  /** Sets lang="si" on `el` when its text has Sinhala, and removes it when not. */
  function markLang(el) {
    if (!el) return;
    if (hasSinhala(el.textContent)) el.setAttribute("lang", "si");
    else el.removeAttribute("lang");
  }

  /** Shows `text` in `el` (textContent, never HTML) and marks its language. */
  function setText(el, text) {
    if (!el) return;
    el.textContent = text;
    markLang(el);
  }

  const api = { hasSinhala, markLang, setText };
  if (typeof window !== "undefined") window.ArvexScriptLang = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;  // node, for the tests
})();
