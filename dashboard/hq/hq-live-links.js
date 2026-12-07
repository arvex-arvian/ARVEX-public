"use strict";
// LIVE's jump links (#1125), like the old /office/ page's: one per section. Each goes to #live-<key>, so the back
// button walks them, and an address with one opens LIVE at that section (hq.js's router asks liveTab).
const LIVE_SECTIONS=[["now","Working now"],["slow","Slowing down"],["tickets","Tickets"],["prs","Review queue"],["done","Finished work"],["activity","Activity"],["problems","Problems"]];
const liveJumpLinks=()=>'<nav class="lv-jump" aria-label="LIVE sections">'+LIVE_SECTIONS.map(s=>'<a class="chipb" href="#live-'+s[0]+'">'+esc(s[1].toUpperCase())+'</a>').join("")+'</nav>';
const liveAnchor=k=>'<span class="lv-anchor" id="live-'+k+'"></span>';
// "#live-problems" -> "problems"; a tab's hash, an unknown section or anything else -> null
function liveSection(h){const m=/^#?live-([a-z]+)$/.exec(String(h||"").toLowerCase());return m&&LIVE_SECTIONS.some(s=>s[0]===m[1])?m[1]:null}
const liveTab=h=>liveSection(h)?"live":null;
// scroll LIVE to the section the address names. Before the real data has drawn it (the page just opened), the section
// waits and renderLive's liveJumpTo() goes there once; later reloads never move the page.
let liveJumpWant=null;
function liveJumpTo(h){const k=h===undefined?liveJumpWant:liveSection(h);liveJumpWant=null;if(!k)return;
 const e=DATA&&document.getElementById("live-"+k);if(e&&e.scrollIntoView)e.scrollIntoView({block:"start"});else liveJumpWant=k}
