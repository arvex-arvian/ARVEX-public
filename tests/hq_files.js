// The HQ page's own scripts in load order (#1627): hq-core.js, the hq-<tab>.js files, then hq.js.
// Keep the STANDALONE list in step with tests/hq_files.py (test_hq_page.py compares them).
"use strict";
const fs = require("fs");
const path = require("path");

const STANDALONE = ["hq-range.js", "hq-levels.js", "hq-watch.js", "hq-gestures.js", "hq-hand.js",
  "hq-range-base.js", "hq-range-plots.js", "hq-watch-base.js", "hq-watch-sections.js", "hq-watch-charts.js",
  "hq-theme.js"];
// the split standalone modules in load order (#1712); each harness loads all of a module's files
const WATCH = ["hq-watch-base.js", "hq-watch-sections.js", "hq-watch-charts.js", "hq-watch.js"];
const RANGE = ["hq-range-base.js", "hq-range-plots.js", "hq-range.js"];

function hqFiles(dir) {
  const tabs = fs.readdirSync(dir)
    .filter((n) => /^hq-.+\.js$/.test(n) && n !== "hq-core.js" && !STANDALONE.includes(n)).sort();
  return ["hq-core.js", ...tabs, "hq.js"].map((n) => path.join(dir, n));
}

module.exports = { STANDALONE, WATCH, RANGE, hqFiles };
