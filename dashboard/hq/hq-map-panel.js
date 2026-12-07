"use strict";
// HQ's MAP tab, part 3 of 3: clicks, the side panel, worker rows, the group drawer and start-up (moved from hq.js, #1712).
// clicks (#1193): a particle opens that worker; a group flies in and opens its drawer; in a group a role opens its
// panel; the face opens the shared knowledge; empty space, Esc and the back button step back one level
function pick(mx,my){let b=null,bd=1e9;nodes.forEach(n=>{if(!n.j||n.sx===undefined)return;const d=Math.hypot(n.sx-mx,n.sy-my);if(d<Math.max(n.sr,14)&&d<bd){bd=d;b=n}});return b}
function pickWorker(mx,my){let b=null,bd=1e9;PICK.forEach(p=>{const d=Math.hypot(p.x-mx,p.y-my);if(d<p.r&&d<bd){bd=d;b=p}});return b}
function hubAt(mx,my){return hubs.find(h=>Math.hypot(h.sx-mx,h.sy-my)<22||Math.hypot(h.slx-mx,h.sly-my)<50)}
// the zoom and centre that fit a group between the top bar, the hint, the open panel (left) and drawer (right, or
// the bottom sheet on phones); with nothing open it is v13's zoom
function fitGroup(h){
 const rl=panelOpen&&W>=900?Math.min(440,W):0,rr=drawerOpen&&W>600?Math.min(440,W):0,rb=drawerOpen&&W<=600?H*.58:0;
 if(!rl&&!rr&&!rb)return{z:2.3,c:{x:h.x*.85+hubs.cx*.15-W/2,y:h.y*.85+hubs.cy*.15-H/2}};
 let x0=h.x,x1=h.x,y0=h.y,y1=h.y;nodes.forEach(n=>{if(n.j&&n.hub===h){x0=Math.min(x0,n.x);x1=Math.max(x1,n.x);y0=Math.min(y0,n.y);y1=Math.max(y1,n.y)}});
 const top=W<600?110:100,bot=rb?rb+12:80,aw=Math.max(160,W-rl-rr-(W<600?60:140)),ah=Math.max(90,H-top-bot-40);
 const z=Math.max(rb?.8:1,Math.min(2.3,aw/Math.max(1,x1-x0),ah/Math.max(1,y1-y0)));
 const cx=(x0+x1)/2,cy=(y0+y1)/2,sx=rl+(W-rl-rr)/2,sy=top+ah/2+20;return{z,c:{x:cx-W/2+(W/2-sx)/z,y:cy-H/2+(H/2-sy)/z}}}
function setFocus(i,now){focus=i;let z1=1,c1={x:0,y:0};
 if(i>=0){const f=fitGroup(hubs[i]);z1=f.z;c1=f.c}
 tw={t0:performance.now(),d:(reduce||now)?0:950,z0:zoom,z1,c0:{x:cam.x,y:cam.y},c1};
 hubs.forEach(h=>{const want=h.i===i?1:0;if(h.exW!==want){h.exW=want;h.exT0=performance.now()+(want?260:0)}if(reduce||now)h.exT0=-1e9});
 $("mp-view").textContent=i<0?"ALL GROUPS":DEPTS[i].n+" · "+DEPTS[i].jobs.length+" ROLES";syncBack();kick()}
const refocus=()=>{if(focus>=0)setFocus(focus)};
function syncBack(){const b=$("mp-back");b.classList.toggle("on",focus>=0||panelOpen);b.textContent=panelOpen&&focus>=0?"‹ "+DEPTS[focus].n:"‹ ALL GROUPS";
 document.body.classList.toggle("mp-dr",drawerOpen)}
// One step back, the last step reversed: worker or role panel -> group (camera and drawer) -> all groups
function goBack(){if(panelOpen){closeP();return}
 if(drawerOpen||focus>=0){closeDrawer();setFocus(-1)}}
function openGroup(i){closeP();openDrawer(i);setFocus(i)}

// glass side panel: grows out of the clicked node and shrinks back into it (CSS clip-path from --ox / --oy)
let panelOpen=false,lastFocus=null,orgFn=null;
function setOrigin(){const o=(orgFn&&orgFn())||[0,H/2];P.style.setProperty("--ox",Math.round(num(o[0]))+"px");P.style.setProperty("--oy",Math.round(num(o[1]))+"px")}
function openP(html,org){PC.innerHTML=html;PC.querySelectorAll(".rv").forEach((el,k)=>el.style.setProperty("--d",Math.min(k,14)));orgFn=org||null;
 if(!panelOpen){setOrigin();lastFocus=document.activeElement;P.classList.add("open");P.setAttribute("aria-hidden","false");panelOpen=true;refocus()}
 P.scrollTop=0;$("x").focus({preventScroll:true});syncBack()}
function closeP(){if(!panelOpen)return;setOrigin();P.classList.remove("open");P.setAttribute("aria-hidden","true");panelOpen=false;
 if(!drawerOpen)hiRole=null;refocus();syncBack();if(lastFocus&&lastFocus.focus)lastFocus.focus({preventScroll:true})}
const nodeAt=j=>()=>{const n=nodes.find(x=>x.j===j);return n&&n.sx!==undefined?[n.sx,n.sy]:[0,H/2]};
function nowBox(j){
 if(!DATA)return '<div class="box">'+(failed?"Can't reach the office data.":"Reading the office data…")+'</div>';
 const w=roleWork(j.role);return w.length?w.slice(0,6).map(o=>'<div class="box"><b>#'+esc(o.n)+'</b> '+lnk(o.url,esc(o.title))+'<div style="color:var(--dim);font-size:12px;margin-top:2px">'+esc(o.what)+'</div></div>').join(""):'<div class="box">Idle right now.</div>'}
const mpSpark=(v,w,h)=>v.map((y,k)=>(k?"L":"M")+(k*w/(v.length-1)).toFixed(1)+","+(h-y*h/60).toFixed(1)).join(" ");
function jobHTML(j){const d=j.dept,di=DEPTS.indexOf(d),k=d.jobs.indexOf(j),sibs=d.jobs.filter(x=>x!==j).slice(0,3),st=j.st||"d",work=j.work||[];let now;
 if(DATA)now=nowBox(j);
 else{const x=MAP_EX[j.role]||["d","",(k%3?"0 tickets":"no ticket"),(2+((di*7+k*5)%20))+" h ago"];let s=k*31+di*7+3;const r=()=>(s=(s*16807)%2147483647)/2147483647;
  const act=Array.from({length:14},(_,i)=>st==="w"?20+i*2.4+r()*14:st==="q"?16+Math.sin(i)*8+r()*8:4+r()*8),sp=mpSpark(act,300,56);
  now='<div class="now'+(st==="d"?" idle":"")+'">'+(x[1]?esc(x[1]):"Idle. No ticket assigned; ready when the coordinator hands one out.")+'</div>'
  +'<h4>ACTIVITY · LAST 14 DAYS</h4><svg viewBox="0 0 300 56" preserveAspectRatio="none" aria-hidden="true"><path d="'+sp+' L300,56 L0,56 Z" fill="rgba(94,232,201,.10)"/><path d="'+sp+'" fill="none" stroke="#5ee8c9" stroke-width="1.6" vector-effect="non-scaling-stroke"/></svg>'
  +'<div class="pkp"><span><i>LOAD</i>'+esc(x[2].toUpperCase())+'</span><span><i>LAST ACTIVE</i>'+esc(x[3].toUpperCase())+'</span></div>'}
 return '<div class="ptag" style="color:'+d.c+'">'+esc(d.n)+' · '+LADN[j.level]+'<span class="mpill '+st+'">● '+ST[st]+'</span></div>'
 +'<h2>'+esc(j.name)+'</h2><div class="sub">'+esc(d.n.toLowerCase())+' · '+esc(d.sub)+'</div>'+(DATA?"":'<span class="mp-ex">EXAMPLE DATA</span>')
 +'<h4>RIGHT NOW</h4>'+now
 +(work.length?'<h4>WORKERS ON THIS ROLE · WORKING FIRST</h4>'+work.map(x=>wRow(x,"mw")).join(""):"")
 +'<h4>BUILDS ON</h4>'+sibs.map(x=>'<span class="chip">'+esc(x.name)+'</span>').join("")
 +'<h4>THE LADDER</h4><table>'+["led","assisted","auto"].map(l=>'<tr class="'+(l===j.level?"on":"")+'"><td>'+LADN[l]+'</td><td>'+LAD[l]+'</td></tr>').join("")+'</table>'
 +'<h4>THE HUMAN</h4><div class="box">Dilshan approves looks and presses Submit/Publish; he types passwords and codes.</div>'
 +'<h4>YOUR STATUS</h4><div class="sb">'+["Not started","In development","Live"].map(x=>'<button class="'+(j.status===x?"on":"")+'" data-s="'+x+'" aria-pressed="'+(j.status===x)+'">'+x.toUpperCase()+'</button>').join("")+'</div>'}
function openJob(j){hiRole=j;openP(jobHTML(j),nodeAt(j));bindJob(j);kick()}
function bindJob(j){PC.querySelectorAll(".sb button").forEach(b=>b.onclick=()=>{j.status=b.dataset.s;save();PC.innerHTML=jobHTML(j);bindJob(j);renderSum();kick()})}
function brainHTML(){return '<div class="ptag">CENTRE · CORE</div><h2>ARVEX</h2><div class="sub">Shared knowledge every group pulls from</div>'+(DATA?"":'<span class="mp-ex">EXAMPLE DATA</span>')
 +'<h4>OFFICE NOW'+estTag({estimate:ALL_EST})+'</h4><div class="pkp"><span><i>WORKING</i>'+ALL.w+'</span><span><i>WAITING</i>'+ALL.q+'</span><span><i>IDLE</i>'+ALL.d+'</span><span><i>JOBS PLACED</i>'+MAPW.placed+'/'+MAPW.expected+'</span></div><h4>SHARED KNOWLEDGE</h4>'+BRAIN.map(b=>'<div class="box">'+esc(b)+'</div>').join("")}
function openBrain(){hiRole=null;openP(brainHTML(),()=>faceXY.slice())}

// ---- worker rows, the worker panel and the group drawer (#1193, option C) --------------------------------------
const ticketOf=ref=>DATA&&(DATA.tickets||[]).find(t=>t&&String(t.number)===String(ref));
const hasRef=ref=>ref!==undefined&&ref!==null&&ref!=="";
// a ticket links to its own url from data.json, else to the repo's issue on data.json's web host; lnk() checks both
function ticketHref(ref){const t=ticketOf(ref);if(t&&t.url)return t.url;const b=repoWeb();return b&&/^\d+$/.test(String(ref))?b+"/issues/"+ref:""}
const tLink=ref=>hasRef(ref)?lnk(ticketHref(ref),"#"+esc(ref)):"—";
const jobTitle=w=>{const t=ticketOf(w.ref);return t&&t.title?t.title:w.title||"No title"};
const runText=w=>hasRef(w.run)?"#"+esc(w.run):"—";
function wRow(it,cls,extra){const w=it.w;
 return '<div class="'+cls+'" role="button" tabindex="0" data-k="'+it.k+'"'+(extra||"")+'><i class="lt '+it.st+'" title="'+ST[it.st]+'"></i><b>'+tLink(w.ref)+'</b><span>'+esc(jobTitle(w))+'</span>'
  +'<em class="rl">'+esc(it.job.name)+' · '+esc(w.role)+'</em><em>'+esc(w.workflow||"—")+' · RUN '+runText(w)+' · '+it.model.toUpperCase()+' (EST.)</em></div>'}
function workerHTML(it){const w=it.w,j=it.job,d=j.dept,others=j.work.filter(x=>x!==it),s=String(w.status||"").toLowerCase();
 const known=RUN_ST.has(s)||/^(queued|requested|pending|waiting)$/.test(s);
 return '<div class="ptag rv" style="color:'+d.c+'">'+esc(d.n)+' · '+esc(String(w.role||"").toUpperCase())+'<span class="mpill '+it.st+'">● '+ST[it.st]+'</span></div>'
 +'<h2 class="rv">'+esc(j.name)+'</h2><div class="sub rv">office role "'+esc(w.role)+'"'+(w.group?' · stage '+esc(w.group):'')+(it.fb?' · no matching role, shown with OPERATIONS':'')+'</div>'+(DATA?'':'<span class="mp-ex rv">EXAMPLE DATA</span>')
 +'<h4 class="rv">CURRENT JOB</h4><div class="now rv">'+esc(jobTitle(w))+'</div>'
 +'<table class="rv"><tr><td>TICKET</td><td>'+tLink(w.ref)+'</td></tr><tr><td>WORKFLOW</td><td>'+esc(w.workflow||"—")+'</td></tr>'
 +'<tr><td>RUN</td><td>'+(hasRef(w.run)?lnk(w.url,runText(w)):"—")+'</td></tr><tr><td>MODEL</td><td>'+it.model+'<span class="est">ESTIMATE</span></td></tr>'
 +'<tr><td>TIME ON JOB</td><td>'+minText(it.mins)+'</td></tr><tr><td>STATUS</td><td>'+(esc(s.replace(/_/g," "))||"none")+(known?"":" (not a known status, counted as waiting)")+'</td></tr></table>'
 +'<h4 class="rv">OTHER JOBS ON THIS ROLE · '+others.length+'</h4>'+(others.length?others.map(x=>wRow(x,"mw rv")).join(""):'<div class="now idle rv">None right now.</div>')}
function openWorker(it,org){if(!it)return;const di=DEPTS.indexOf(it.job.dept);
 if(focus!==di||!drawerOpen)openGroup(di);
 hiRole=it.job;openP(workerHTML(it),org||(()=>it.sx!==undefined&&focus===di?[it.sx,it.sy]:nodeAt(it.job)()));kick()}

let drawerOpen=false,drawerGroup=-1,hiRole=null;
function drawerHTML(i){const d=DEPTS[i],list=d.jobs.flatMap(j=>j.work||[]).sort(workerOrder),idle=d.jobs.filter(j=>!(j.work||[]).length),wk=list.filter(x=>x.st==="w").length,fb=list.filter(x=>x.fb).length;
 return '<div class="dt dr" style="color:'+d.c+';--i:0">'+esc(d.n)+' · DEEP DIVE</div><h3 class="dr" style="--i:1">'+esc(d.n)+'</h3>'
 +'<div class="ds dr" style="--i:2">'+list.length+' workers · <span class="dw">'+wk+' working</span> · <span class="dq">'+(list.length-wk)+' waiting</span> · '+idle.length+' idle roles'+(fb?' · '+fb+' with no matching role':'')+'</div>'
 +(DATA?'':'<span class="mp-ex dr" style="--i:2">EXAMPLE DATA</span>')
 +(list.length?'<h4 class="dr" style="--i:3">EVERY WORKER · WORKING FIRST</h4>'+list.map((it,k)=>wRow(it,"mw",' style="--i:'+Math.min(k+3,24)+'"')).join(""):'<h4 class="dr" style="--i:3">NOBODY ON A JOB IN THIS GROUP</h4>')
 +(idle.length?'<h4 class="dr" style="--i:4">IDLE ROLES</h4><div class="dr" style="--i:5">'+idle.map(j=>'<span class="idle">'+esc(j.name)+'</span>').join("")+'</div>':"")}
function openDrawer(i){drawerGroup=i;DC.innerHTML=drawerHTML(i);
 if(!drawerOpen){DR.classList.add("open");DR.setAttribute("aria-hidden","false");drawerOpen=true}
 DR.scrollTop=0;syncBack()}
function closeDrawer(){if(!drawerOpen)return;DR.classList.remove("open");DR.setAttribute("aria-hidden","true");drawerOpen=false;drawerGroup=-1;hiRole=null;syncBack()}
// rows in the drawer and the panels: click or Enter opens that worker (a click on the ticket link just follows it)
function mwOpen(e){const t=e.target;if(!t||!t.closest||t.closest("a"))return;const b=t.closest(".mw");if(!b)return;
 if(e.type==="keydown"){if(e.key!=="Enter"&&e.key!==" ")return;if(e.preventDefault)e.preventDefault()}
 const it=MAPW.list[+b.dataset.k];if(it)openWorker(it,b.closest("#mp-dc")?nodeAt(it.job):null)}
function mwHover(e){const b=e.target&&e.target.closest&&e.target.closest(".mw");if(!b)return;const it=MAPW.list[+b.dataset.k];if(!it)return;
 DC.querySelectorAll(".mw.hi").forEach(x=>x.classList.remove("hi"));b.classList.add("hi");hiRole=it.job;kick()}

// hover tooltip on a particle
let hiTip=null,tipFor=null,nearRole=null;
function tip(it){tipFor=it;hiTip=it;const T2=$("mp-tip");if(!it){T2.classList.remove("on");return}
 T2.innerHTML='<i>● '+ST[it.st]+' · '+esc(String(it.w.role||"").toUpperCase())+'</i>'+(hasRef(it.w.ref)?'#'+esc(it.w.ref)+' · ':'')+esc(jobTitle(it.w));T2.classList.add("on");placeTip()}
function placeTip(){if(!tipFor)return;const T2=$("mp-tip"),w=T2.offsetWidth,h=T2.offsetHeight;
 T2.style.left=Math.max(8,Math.min(W-w-8,num(tipFor.sx)+14))+"px";T2.style.top=Math.max(8,Math.min(H-h-8,num(tipFor.sy)-h-12))+"px"}

let DR,DC;
function mapInit(){
 reduce=typeof matchMedia==="function"&&matchMedia("(prefers-reduced-motion: reduce)").matches;
 cv=$("cv");g=cv.getContext("2d");P=$("panel");PC=$("pc");DR=$("mp-drawer");DC=$("mp-dc");mpScene=$("mp-scene");rf=document.createElement("canvas");rfg=rf.getContext("2d");
 cv.addEventListener("pointermove",e=>{if(e.pointerType==="mouse"){mouseSeen=true;mt.x=(e.clientX/W-.5)*2;mt.y=(e.clientY/H-.5)*2}
  const wk=e.pointerType==="mouse"?pickWorker(e.clientX,e.clientY):null;if((wk&&wk.it)!==tipFor){tip(wk?wk.it:null);kick()}
  let nr=null,bd=90;nodes.forEach(m=>{if(m.j&&m.sx!==undefined){const d=Math.hypot(m.sx-e.clientX,m.sy-e.clientY);if(d<bd){bd=d;nr=m.j}}});nearRole=nr;
  const n=focus>=0?pick(e.clientX,e.clientY):null,h=hubAt(e.clientX,e.clientY),nh=n?{hub:n.hub}:(h?{hub:h}:null);
  if((nh&&nh.hub)!==(hover&&hover.hub)){hover=nh;kick()}cv.style.cursor=(wk||nh||Math.hypot(e.clientX-faceXY[0],e.clientY-faceXY[1])<hubs.R*.7*zoom)?"pointer":"default"});
 cv.addEventListener("pointerleave",()=>{mt.x=0;mt.y=0;nearRole=null;if(tipFor)tip(null);hover=null;kick()});
 cv.onclick=e=>{const mx=e.clientX,my=e.clientY,[bx,by]=faceXY;
  const wk=pickWorker(mx,my);if(wk){tip(null);openWorker(wk.it,()=>[wk.it.sx,wk.it.sy]);return}
  if(focus>=0){const n=pick(mx,my);if(n){openJob(n.j);return}}
  const h=hubAt(mx,my);if(h){openGroup(h.i);return}
  if(Math.hypot(mx-bx,my-by)<hubs.R*.7*zoom){openBrain();return}
  goBack()};
 addEventListener("keydown",e=>{if(cv.style.display==="none")return;const n=hubs.length;
  if(e.key==="ArrowRight"||e.key==="ArrowLeft"){if(e.target&&e.target.closest&&e.target.closest("#panel,#mp-drawer"))return;openGroup(e.key==="ArrowRight"?(focus+1)%n:(focus<=0?n-1:focus-1))}
  if(e.key==="Escape")goBack()});
 $("mp-back").onclick=goBack;$("x").onclick=()=>closeP();$("mp-dx").onclick=()=>{closeP();closeDrawer();setFocus(-1)};
 [PC,DC].forEach(el=>{el.addEventListener("click",mwOpen);el.addEventListener("keydown",mwOpen)});
 DC.addEventListener("pointerover",mwHover);DC.addEventListener("focusin",mwHover);
 DC.addEventListener("pointerleave",()=>{if(!panelOpen){hiRole=null;DC.querySelectorAll(".mw.hi").forEach(x=>x.classList.remove("hi"));kick()}});
 mapClock();addEventListener("resize",size);
 // hand gestures (hq-hand.js, #1218), the same as CARDS: swipe moves the highlight between groups, a five-finger
 // pinch picks it, an open hand opens its drawer, and a pinch with a drawer or panel open goes one step back
 let hm=-1;const hmShow=()=>{const h=hubs.find(x=>x.i===hm);hover=h?{hub:h}:null;kick()};  // by the group's key, not its slot
 globalThis.HQ_MAP={on:()=>cv.style.display!=="none",isOpen:()=>drawerOpen||panelOpen,close:goBack,
  step:d=>{const n=hubs.length;if(!n)return;hm=hm<0?(d>0?0:n-1):((hm+d)%n+n)%n;hmShow()},
  pick:on=>{if(!on){if(hover){hover=null;kick()}}else if(hubs.length){if(hm<0)hm=0;hmShow()}},
  open:()=>{if(hubs.length){if(hm<0)hm=0;openGroup(hubs[hm].i)}}}}
function save(){const s={};DEPTS.forEach(d=>d.jobs.forEach(j=>s[d.n+j.name]=j.status));try{localStorage.setItem("officemap",JSON.stringify(s))}catch(e){}}
