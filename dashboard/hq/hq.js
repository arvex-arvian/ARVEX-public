"use strict";
// ARVEX HQ, built from the frozen v13 design (prototype-v13.html next to this file, kept unchanged for reference).
// The look, tabs, colours and canvas drawing are v13's. Parts with real office data read ../office/data.json and
// ../office/history.json (same origin, refreshed every 10 minutes); everything else keeps v13's EXAMPLE DATA label.
// No AI calls and no outside requests. Every value that comes from the data goes through esc() or num().

// ---- LIVE -------------------------------------------------------------------------------------------------------
// LIVE ticket list state (survives the 2-minute data refresh)
let qf="All",qq="",qshown=TOKENS.liveFirst,qr=14,tkf="all",liveMore={};
function qTickets(){const r=qTicketsHTML(DATA?ticketRows(DATA):QROWS,qf,qq,qshown);$("q-tl").innerHTML=r.html;$("q-more").style.display=r.more?"inline-block":"none"}
// light or dark (#1233): the choice stays in this browser; anything but "light" is the dark default
function setTheme(t,save){THEME=t==="light"?"light":"dark";document.body.classList.toggle("hq-light",THEME==="light");
 if(save)try{localStorage.setItem("hqTheme",THEME)}catch(e){/* private mode: the theme still changes for now */}
 if($("hq-theme"))$("hq-theme").textContent=(THEME==="light"?"DARK":"LIGHT")+" THEME"}
function renderLive(){
 $("v-live").innerHTML=DATA?liveReal(DATA,qf,liveMore):(failed?'<div class="wban" style="margin-top:6px"><i></i><b style="font-size:22px">Offline</b><span>Can\'t reach the office data. Showing example data.</span></div>':"")+liveExample(qf);
 $("q-s").value=qq;qTickets();
 $("q-chips").querySelectorAll("button").forEach(b=>b.onclick=()=>{qf=b.dataset.c;$("q-chips").querySelectorAll("button").forEach(x=>x.classList.toggle("on",x===b));qTickets()});
 $("q-s").oninput=e=>{qq=e.target.value.toLowerCase();qTickets()};$("q-more").onclick=()=>{qshown+=TOKENS.liveStep;qTickets()};
 $("v-live").querySelectorAll("[data-more]").forEach(b=>b.onclick=()=>{liveMore[b.dataset.more]=true;renderLive()});
 if($("hq-refresh"))$("hq-refresh").onclick=()=>{loadData()};
 if(DATA)liveJumpTo(); // a #live-<section> address from the page opening, now that the section is drawn
 if($("hq-theme"))$("hq-theme").onclick=()=>setTheme(THEME==="light"?"dark":"light",true)}
function qTrend(){$("q-tr").innerHTML=trendHTML(qr,HIST);$("q-rg").querySelectorAll("button").forEach(b=>b.classList.toggle("on",+b.dataset.r===qr))}
// a history.json the time range can't draw costs the charts only (#1233): the other tabs still render after it
function renderRange(root){try{globalThis.HQ_RANGE.render(root,HIST)}catch(e){console.error("HQ charts:",e);root.innerHTML='<div class="card m">Charts unavailable: the office history could not be drawn. The other tabs still work.</div>'}}
function renderCharts(){$("v-charts").innerHTML=chartsHTML(DATA,HIST);
 if($("hr-root")){renderRange($("hr-root"));return}
 $("q-rg").querySelectorAll("button").forEach(b=>b.onclick=()=>{qr=+b.dataset.r;qTrend()});qTrend()}
function renderTk(){$("v-tickets").innerHTML=ticketsHTML(DATA,tkf);$("v-tickets").querySelectorAll(".chipb").forEach(b=>b.onclick=()=>{tkf=b.dataset.f;renderTk()})}
function renderData(){
 LIT=working();
 const typing=document.activeElement&&document.activeElement.id==="q-s";
 if(!typing)renderLive();
 renderCharts();renderEarn();$("v-team").innerHTML=teamHTML(DATA);renderTk();renderCards();
 mapStates();mapHud();if(tipFor)tip(null);if(drawerOpen)DC.innerHTML=drawerHTML(drawerGroup);kick()} // the drawer keeps its group, with the new rows
// a request that never answers (the phone changes network mid-download) is cut off, so LIVE's reload chain goes on
async function getJSON(u){const c=new AbortController(),t=setTimeout(()=>c.abort(),TOKENS.dataTimeoutMs);
 try{const r=await fetch(u,{cache:"no-cache",signal:c.signal});if(!r.ok)throw new Error(u+" "+r.status);return await r.json()}finally{clearTimeout(t)}}
// One reload chain (#1446): every 2 minutes like the old /office/ page, and Refresh or coming back to the tab starts it
// again, so the "next refresh in" countdown is always true. A load already under way is shared, never doubled.
let reloadAt=0,reloadTimer=0,loading=null;
function loadData(){
 if(!loading)loading=fetchData().finally(()=>{loading=null;clearTimeout(reloadTimer);reloadAt=Date.now()+TOKENS.pollMs;reloadTimer=setTimeout(loadData,TOKENS.pollMs);liveNext()});
 liveNext();return loading}
// "next refresh in 1 min 40 s"; while a load runs, "refreshing"
const nextText=(ms,busy)=>{if(busy)return"refreshing…";const s=Math.max(0,Math.ceil(ms/1000));return"next refresh in "+(s<60?s+" s":Math.floor(s/60)+" min"+(s%60?" "+s%60+" s":""))};
// before the first load has set the next one, the next is a whole interval away
const liveNextText=()=>nextText(reloadAt?reloadAt-Date.now():TOKENS.pollMs,!!loading);
function liveNext(){const e=$("live-next");if(e)e.textContent=liveNextText()}
async function fetchData(){
 const[d,h]=await Promise.allSettled([getJSON(TOKENS.dataUrl),getJSON(TOKENS.historyUrl)]);
 if(d.status==="fulfilled"&&d.value&&Array.isArray(d.value.tickets)&&Array.isArray(d.value.prs)){DATA=d.value;failed=false;loadedAt=Date.now()}else failed=true;
 if(h.status==="fulfilled"&&h.value&&Array.isArray(h.value.snapshots))HIST=h.value;
 renderData()}

function feedsInit(){feedsRender();loadFeeds();setInterval(loadFeeds,FEED.pollMs)}

// ---- tabs and deep links ----------------------------------------------------------------------------------------
const VIEWS={map:null,watch:"v-watch",live:"v-live",jobs:"v-jobs",charts:"v-charts",usage:"v-usage",earn:"v-earn",videos:"v-videos",team:"v-team",tickets:"v-tickets",todo:"v-todo",tree:null,sum:"sum",drums:"v-drums"};
function showTab(tab,write){const b=document.querySelector('#tabs button[data-t="'+tab+'"]');document.querySelectorAll("#tabs button").forEach(x=>x.classList.toggle("on",x===b));
 document.querySelectorAll(".view").forEach(v=>v.style.display="none");cv.style.display=tab==="map"?"block":"none";document.body.classList.toggle("tab-map",tab==="map");tcv.style.display=tab==="tree"?"block":"none";$("hint").style.display=tab==="map"?"block":"none";
 if(VIEWS[tab])$(VIEWS[tab]).style.display="block";if(tab!=="map"){closeP();if(tipFor)tip(null)}else kick();if(tab==="tree")tsize();
 $("v-cards").style.display=tab==="cards"?"block":"none";if(tab==="cards")crStart();else crStop();if(tab==="jobs")jobsStart();else jobsStop();
 $("v-gallery").style.display=tab==="gallery"?"block":"none";if(tab==="gallery")galStart();else galStop(); // the room walks only while shown
 if(globalThis.HQ_LEVELS){if(tab==="watch")HQ_LEVELS.start();else HQ_LEVELS.stop()} // the live levels connect only while WATCH is open
 if(write&&tabFromHash(location.hash)!==tab)try{history.replaceState(null,"","#"+(TAB_HASH[tab]||tab))}catch(e){/* file:// or sandboxed: the tab still shows */}
 const bar=$("tabs");if(b&&bar.scrollWidth>bar.clientWidth)bar.scrollLeft=b.offsetLeft-(bar.clientWidth-b.offsetWidth)/2}

function start(){
 try{setTheme(localStorage.getItem("hqTheme"),false)}catch(e){/* no storage: dark */}
 SUM=$("sum");tcv=$("tcv");tg=tcv.getContext("2d");mapInit();
 try{const s=JSON.parse(localStorage.getItem("officemap")||"{}");DEPTS.forEach(d=>d.jobs.forEach(j=>{if(s[d.n+j.name])j.status=s[d.n+j.name]}))}catch(e){}
 try{TD=JSON.parse(localStorage.getItem("todo")||"{}")}catch(e){}
 renderSum();renderTodo();
 feedsInit(); // VIDEOS, WATCH and TREE: the PC's feed files (#1187)
 crInit();jobsInit();galInit();if(globalThis.HQ_DRUMS)HQ_DRUMS.drumsInit(null); // DRUMS (#2168)
 renderUsage();setInterval(renderUsage,60e3); // the ages and the day move on between refreshes
 renderData(); // v13's example content until the office data arrives
 setInterval(watchTick,1000);
 tcv.onclick=e=>{const y=e.clientY-60;let b=null,bd=30;TN.forEach((n,i)=>{const d=Math.hypot(n.x-e.clientX,n.y-y);if(d<bd){bd=d;b=i}});tsel=b};
 document.querySelectorAll("#tabs button").forEach(b=>b.onclick=()=>showTab(b.dataset.t,true));
 // a LIVE jump link (#live-problems) keeps LIVE open and scrolls to its section (#1125)
 addEventListener("hashchange",()=>{const tab=tabFromHash(location.hash)||liveTab(location.hash);if(tab)showTab(tab,false);liveJumpTo(location.hash)});
 addEventListener("resize",tsize);tsize();tdraw();showTab(tabFromHash(location.hash)||liveTab(location.hash)||"todo",false);liveJumpTo(location.hash);
 liveTipsInit($("v-live")); // the exact number on a LIVE bar, on hover or tap
 size();setInterval(mapClock,30000);
 loadData();setInterval(liveNext,1000); // loadData() schedules the next load itself
 loadExtra();setInterval(loadExtra,TOKENS.extraPollMs); // CARDS and INBOX extras (#1183, #1185)
 document.addEventListener("visibilitychange",()=>{if(!document.hidden&&Date.now()-loadedAt>60e3)loadData()})}
if(!globalThis.HQ_NO_START)start(); // tests/hq_harness.js loads this file without a page
