"use strict";
// HQ's VIDEOS, WATCH and TREE tabs, which read the PC's feed files (moved from hq.js, #1712).
// feedsInit, which sets their poller, stays in hq.js with the other timers (tests/test_hq_parity.py reads them there).
// ---- VIDEOS, WATCH and TREE (#1187): real data from scripts/bug_watch_feed.py, which writes ../office/bugs/events.json
// (the bug watch feed, same shape as the old /office/bugs/ page) and ../office/videos.json once a minute on the PC.
// Nothing here is made up: what the PC doesn't record shows as "not tracked yet", "stats not connected" or a dash.
const FEED={eventsUrl:"../office/bugs/events.json",ticketsUrl:"../office/bugs/tickets.json",videosUrl:"../office/videos.json",pollMs:60e3};
let WF=null,WTK=null,VF=null,feedTried=false,sumSeen,TSTEPS=null;
const DAYN=["Sun","Mon","Tue","Wed","Thu","Fri","Sat"],MONN=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
const hm12=(h,m)=>(h%12||12)+":"+String(m).padStart(2,"0")+(h<12?" am":" pm");
const NOREAD=(title,meta,why)=>'<div class="card chart"><h5>'+title+'</h5><div class="m">'+meta+'</div><div style="padding:34px 0;text-align:center;color:var(--dim);font-size:12px">'+(why||"No readings yet")+'</div></div>';
const chartOr=(title,meta,series,labels)=>labels.length>1&&series.some(s=>s.v.length>1)?lineChart(title,meta,series,labels):NOREAD(title,meta);

// WATCH: the same dashboard as bug-watch-full.html. All of it lives in the hq-watch*.js pieces (#1372); add sections in hq-watch-sections.js, not here.
const watchOpt=()=>({tried:feedTried});
const watchBanner=(F,nowMs)=>BugWatch.banner(F,nowMs,watchOpt());
const watchView=(F,TK,nowMs)=>BugWatch.html(F,BugWatch.tickets(DATA,TK),nowMs,watchOpt());
function renderWatch(){BugWatch.render($("v-watch"),WF,BugWatch.tickets(DATA,WTK),Date.now(),watchOpt())}

// VIDEOS: the posting days are the plan's (Mon/Thu Revo, Tue/Fri Nova, Wed/Sat Byte); the times come from the feed
// (arvex/youtube/slots.py, which Dilshan can move by voice); until it arrives, channels.py's defaults
const VCH=[["revo","Revo","Engine in 30",[1,4],["11:00","18:00"]],["nova","Nova","AI in 30 Seconds",[2,5],["11:00"]],["byte","Byte","Cloud & Cyber in 30",[3,6],["12:00"]]];
const MEL="Australia/Melbourne";
function melParts(ms){const p={};new Intl.DateTimeFormat("en-US",{timeZone:MEL,hourCycle:"h23",year:"numeric",month:"numeric",day:"numeric",hour:"numeric",minute:"numeric",weekday:"short"}).formatToParts(new Date(ms)).forEach(x=>{p[x.type]=x.value});
 return{y:+p.year,mo:+p.month,d:+p.day,h:+p.hour%24,mi:+p.minute,wd:DAYN.indexOf(p.weekday)}}
function melToMs(y,mo,d,h,mi){const want=Date.UTC(y,mo-1,d,h,mi);let g=want;for(let k=0;k<2;k++){const p=melParts(g);g=want-(Date.UTC(p.y,p.mo-1,p.d,p.h,p.mi)-g)}return g}
const melText=ms=>{const p=melParts(ms);return DAYN[p.wd]+" "+p.d+" "+MONN[p.mo-1]+", "+hm12(p.h,p.mi)};
const hhmmText=t=>{const[h,m]=String(t).split(":").map(Number);return Number.isFinite(h)&&Number.isFinite(m)?hm12(h,m):"?"};
// the next posting slot after nowMs, in Melbourne time (epoch ms), or null
function nextSlot(days,times,nowMs){const p=melParts(nowMs);let best=null;
 for(let k=0;k<8;k++){const dd=new Date(Date.UTC(p.y,p.mo-1,p.d+k));if(!days.includes(dd.getUTCDay()))continue;
  times.forEach(t=>{const[h,mi]=String(t).split(":").map(Number);if(!Number.isFinite(h)||!Number.isFinite(mi))return;
   const ms=melToMs(dd.getUTCFullYear(),dd.getUTCMonth()+1,dd.getUTCDate(),h,mi);if(ms>nowMs&&(best===null||ms<best))best=ms})}
 return best}
function videoChannels(V,nowMs){const by={};((V&&V.channels)||[]).forEach(c=>{if(c&&typeof c==="object")by[c.id]=c});
 return VCH.map(([id,name,sub,days,def])=>{const c=by[id]||null,times=c&&Array.isArray(c.slots)&&c.slots.length?c.slots.map(String):def,nx=nextSlot(days,times,nowMs);
  return{id,name,sub,days:days.map(d=>DAYN[d]).join(" / "),times:times.map(hhmmText).join(" or "),ab:times.length>1,next:nx===null?"":melText(nx),
   published:c?num(c.published):null,scheduled:c?num(c.scheduled):null,last:c&&c.last_upload?String(c.last_upload):"",views:c&&c.views!==null&&c.views!==undefined?num(c.views):null}})}
function videosView(V,nowMs){const ch=videoChannels(V,nowMs),stats=V&&V.stats,rec=((V&&V.recent)||[]).filter(r=>r&&typeof r==="object");
 const lastText=iso=>{const t=Date.parse(iso);return Number.isFinite(t)?melText(t):"never"};
 const days=[],base=new Date(nowMs);base.setHours(0,0,0,0);for(let i=13;i>=0;i--){const d=new Date(base);d.setDate(base.getDate()-i);days.push(d)}
 const perDay=days.map(d=>rec.filter(r=>{const t=Date.parse(r.publish_at);return Number.isFinite(t)&&t>=d.getTime()&&t<d.getTime()+864e5&&t<=nowMs}).length);
 const head=V?'<div style="font-size:12px;color:var(--dim);margin:8px 0 0">From the video feed on the PC, '+esc(agoText(ageMin(V.generated_at)))+(V.public_feed?" · counts and views from YouTube's public feed, checked hourly":V.shorts_folder?" · "+num(V.uploads)+" uploads recorded":" · no Shorts folder on this PC yet")+'</div>'
  :'<div style="font-size:12px;color:var(--dim);margin:8px 0 0">'+(feedTried?"Can't read the video feed (office/videos.json): showing the posting schedule only.":"Loading the video feed…")+'</div>';
 return head+'<div class="kp" style="margin-top:8px">'+ch.map(c=>'<div><b>'+(c.published===null?"—":c.published)+'</b><span>'+c.name.toUpperCase()+' SHORTS PUBLISHED</span></div>').join("")+'<div><b style="font-size:15px">not tracked yet</b><span>PINNED COMMENTS CHECKED</span></div></div><div class="grid2" style="margin-top:14px">'
 +(V?chartOr("Shorts going public per day","MEASURED · last 14 days",[{n:"Published",c:"#b79cff",v:perDay,area:1}],days.map(d=>String(d.getDate()))):NOREAD("Shorts going public per day","last 14 days","No video feed"))
 +(stats&&Array.isArray(stats.best)&&stats.best.length?whbars("Most viewed Shorts","MEASURED · stats report "+esc(stats.generated||""),stats.best.filter(r=>r&&typeof r==="object").slice(0,5).map(r=>[esc(String(r.title||r.video_id||"").slice(0,22)),num(r.views)]),"#7cc4ff")
  :NOREAD("Views","from the YouTube stats report","Stats not connected: no YouTube stats report on this PC yet"))+'</div>'
 +'<h3>CHANNELS</h3>'+ch.map(c=>'<div class="row"><div class="n"><b>'+c.name+' · '+c.sub+'</b><small>'+c.days+' · '+c.times+(c.ab?" (A/B test)":"")+' Melbourne · next slot '+(c.next?esc(c.next):"unknown")
  +' · last upload '+(c.published===null?"unknown":esc(lastText(c.last)))+(c.scheduled?' · '+c.scheduled+' scheduled':'')+' · views '+(c.views===null?"stats not connected":c.views.toLocaleString("en-AU"))+' · pinned comment not tracked yet</small></div>'
  +pill(c.published?"active":"idle",(c.published===null?(V?"NO DATA":"NO FEED"):c.published+" LIVE"))+'</div>').join("")
 +qsec("WEEKLY VIDEO PLAN","6 videos a week, 2 per channel: one hero (Quality start + Fast) and one Fast done right. About A$1.30 a video.",qtg("ESTIMATE"))
 +'<div class="grid2">'+wvbars("Credits we get each week","245 monthly share + 350 daily free = 595 (the plan, not live)",[245,350,595],["Monthly","Daily free","Total"],"#7cc4ff")+whbars("What one 15-second video costs","credits (ESTIMATE)",[["Fast, done right",40],["Hero (Quality start)",120],["All Quality",200]],"#ffb86b")+'</div>'
 +'<div class="card"><h5>The week</h5><div class="m">Revo Mon / Thu, Nova Tue / Fri, Byte Wed / Sat, at the times above (Melbourne)</div>'+qtable(["","MON","TUE","WED","THU","FRI","SAT","SUN"],[["Revo","hero","","","fast","","",""],["Nova","","hero","","","fast","",""],["Byte","","","hero","","","fast",""]])+'</div>'
 +'<div class="card"><h5>Every video, step by step</h5><div style="font-size:13px;line-height:1.5">1. A free storyboard comes to you first. 2. After your OK, one Veo version is made. 3. You watch it and say go. 4. It is uploaded and scheduled. 5. VERIFY: pinned comment checked, Instagram and TikTok posted. The TREE tab shows where the latest Short is.</div></div>'}
function renderVideos(){$("v-videos").innerHTML=videosView(VF,Date.now())}

// TREE: each step's state for the latest Short, from its folder (bug_watch_feed.py); steps nothing records yet say so
const TREE_KEYS=["idea","script","video","approve","youtube","instagram","tiktok","pin","caption","linkcheck","verify"];
const TREE_UNTRACKED=["instagram","tiktok","pin","caption","linkcheck","verify"];
const TST={done:["#9be28b","DONE"],working:["#3fd4ff","WORKING"],waiting:["#ffd27a","WAITING"],todo:["#8d8bb8","NOT YET"],untracked:["#5a587a","NOT TRACKED YET"],unknown:["#5a587a","NO DATA"]};
function treeSteps(V){const L=V&&V.latest,s=(L&&L.steps)||{};
 return TREE_KEYS.map(k=>{const x=s[k];if(x&&typeof x==="object"&&TST[x.state])return{state:x.state,note:String(x.note||"").slice(0,90)};
  if(!V)return{state:"unknown",note:"video feed not loaded"};
  return TREE_UNTRACKED.includes(k)?{state:"untracked",note:"not tracked yet"}:{state:"todo",note:"no Short on this PC yet"}})}
const treeTitle=V=>!V?"Video feed not loaded: every step shows NO DATA":V.latest?"Latest Short: "+String(V.latest.folder||"").slice(0,60)+(V.latest.channel?" · "+String(V.latest.channel):""):"No Short made on this PC yet";
function feedsRender(){renderVideos();renderWatch();TSTEPS=treeSteps(VF)}
async function loadFeeds(){const[e,t,v]=await Promise.allSettled([getJSON(FEED.eventsUrl),getJSON(FEED.ticketsUrl),getJSON(FEED.videosUrl)]);feedTried=true;
 if(e.status==="fulfilled"&&e.value&&typeof e.value==="object"&&!Array.isArray(e.value))WF=e.value; // a failed read keeps the last copy, which then shows as stopped
 if(t.status==="fulfilled"&&Array.isArray(t.value))WTK=t.value;
 if(v.status==="fulfilled"&&v.value&&Array.isArray(v.value.channels))VF=v.value;
 feedsRender()}
let TN=[],tsel=null;
const PIPE=[["IDEA",.5,.07,"#f4d35e"],["SCRIPT",.5,.2,"#ff7a8a"],["VEO VIDEO",.5,.33,"#ff7a8a"],["APPROVE LOOK",.5,.46,"#f9a88a"],["YOUTUBE",.2,.6,"#b79cff"],["INSTAGRAM",.5,.6,"#b79cff"],["TIKTOK",.8,.6,"#b79cff"],["PIN COMMENT",.2,.75,"#7cc4ff"],["CAPTION",.5,.75,"#7cc4ff"],["LINK CHECK",.8,.75,"#7cc4ff"],["VERIFY",.5,.9,"#9be28b"]];
const PE=[[0,1],[1,2],[2,3],[3,4],[3,5],[3,6],[4,7],[5,8],[6,9],[7,10],[8,10],[9,10]];
function tsize(){const d=devicePixelRatio||1;tcv.width=innerWidth*d;tcv.height=(innerHeight-60)*d;tg.setTransform(d,0,0,d,0,0)}
function tdraw(){if(tcv.style.display==="block"){const w=innerWidth,h=innerHeight-60,tt=performance.now()/1000,S=TSTEPS||treeSteps(VF);tg.clearRect(0,0,w,h);
 PE.forEach((e,i)=>{const a=PIPE[e[0]],b=PIPE[e[1]],x1=a[1]*w,y1=a[2]*h,x2=b[1]*w,y2=b[2]*h,flow=S[e[0]].state==="done";tg.strokeStyle=flow?"rgba(255,255,255,.28)":"rgba(255,255,255,.12)";tg.lineWidth=1.3;tg.beginPath();tg.moveTo(x1,y1);tg.lineTo(x2,y2);tg.stroke();
  if(flow)for(let k=0;k<2;k++){const f=(tt*.3+i*.17+k*.5)%1;tg.fillStyle=b[3];tg.beginPath();tg.arc(x1+(x2-x1)*f,y1+(y2-y1)*f,2.4,0,6.28);tg.fill()}});
 TN=PIPE.map((p,i)=>{const x=p[1]*w,y=p[2]*h,sel=tsel===i,st=TST[S[i].state]||TST.unknown,off=S[i].state==="untracked"||S[i].state==="unknown";
  tg.fillStyle=p[3]+(off?"14":"33");tg.beginPath();tg.arc(x,y,sel?22:17,0,6.28);tg.fill();tg.strokeStyle=st[0];tg.lineWidth=S[i].state==="done"?2.4:1.5;if(off)tg.setLineDash([3,3]);tg.stroke();tg.setLineDash([]);
  tg.fillStyle=S[i].state==="done"?"#fff":st[0];tg.beginPath();tg.arc(x,y,4,0,6.28);tg.fill();tg.fillStyle=off?"#8d8bb8":"#e9e6ff";tg.font=(sel?"700 ":"600 ")+"11px sans-serif";tg.textAlign="center";
  const ly=y+(i==10?-28:34);tg.fillText(p[0],x,ly);tg.fillStyle=st[0];tg.font="700 9px sans-serif";tg.fillText(st[1],x,ly+(i==10?-12:13));return{x,y}});
 tg.fillStyle="#8d8bb8";tg.font="10px sans-serif";tg.textAlign="center";tg.fillText(treeTitle(VF)+". Tap a step.",w/2,h-6);if(tsel!==null){tg.fillStyle="#f6dcc4";tg.font="700 12px sans-serif";tg.fillText(PIPE[tsel][0]+": "+S[tsel].note,w/2,h-24)}}
 requestAnimationFrame(tdraw)}
// once a second: SUMMARY follows the office data, WATCH's banner ages, and its charts redraw when their size or data changes
function watchTick(){if(DATA!==sumSeen){sumSeen=DATA;renderSum();renderWatch()} // WATCH lists the open bug tickets from the office data
 if($("v-watch").style.display!=="block")return;
 BugWatch.tick($("v-watch"),WF,Date.now(),watchOpt())}
