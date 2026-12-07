"use strict";
// HQ's MAP tab, part 1 of 3: its state, workers, layout and frame loop (moved from hq.js, #1712).
// hq-map-draw.js draws the groups, swarms and face; hq-map-panel.js holds the clicks, panels and drawer.
// ---- MAP: v13's tree with the CARDS look (#1180, approved mockup map-tree-fx) ------------------------------------
// Glass orbs, light beams with travelling pulses, a perspective floor with fog and a soft reflection, parallax and
// the CARDS easing. Who is working or waiting comes from the office data (working() above); idle roles stay dimmed.
let cv,g,W=0,H=0,dpr=1,P,PC,SUM,tcv,tg,rf,rfg,mpScene,reduce=false;
let nodes=[],hubs=[],focus=-1,zoom=1,cam={x:0,y:0},hover=null,yF=0,tw=null;
const ST={w:"WORKING",q:"WAITING",d:"IDLE"},LADN={led:"HUMAN-LED",assisted:"HUMAN-ASSISTED",auto:"FULLY AUTONOMOUS"};
const CORE={paused:"PAUSED",running:"ONLINE",busy:"AT WORK",offline:"STANDING BY",loading:"STANDING BY"};
// EXAMPLE DATA from the mockup, shown only while the office data can't be read: [state, task, load, last active]
const MAP_EX={
 "frontend-developer":["w","#1180 HQ map, tree with the CARDS look","2 tickets","3 min ago"],
 "voice-engineer":["w","#1133 wake word misses ARVEX in a noisy room","1 ticket","just now"],
 "bug-fix-engineer":["q","Waiting for a log file from the PC","1 ticket","40 min ago"],
 "code-reviewer":["w","Reviewing PR #1176 (spot bot dry run)","3 PRs","1 min ago"],
 "approver":["q","14 PRs waiting for the final check","14 PRs","2 h ago"],
 "qa-tester":["q","Waiting for a build of #1180","1 ticket","25 min ago"],
 "devops-engineer":["w","Gitea runner backup check","1 job","6 min ago"],
 "ui-designer":["w","Glow and reflection tweaks for the map","1 ticket","4 min ago"],
 "content-creator":["w","Revo Short #15 storyboard","1 draft","9 min ago"],
 "copywriter":["q","Gig text waiting for Dilshan's pick","1 draft","1 h ago"]};
// the example roles above as worker rows, so the example map has its particles too (still labelled EXAMPLE DATA)
const MAP_EX_ROWS=Object.entries(MAP_EX).map(([role,x])=>({role,ref:(/#(\d+)/.exec(x[1])||[])[1]||"",title:x[1],status:x[0]==="w"?"in_progress":"queued",workflow:"Office pipeline"}));

// MAP workers (#1193): every unfinished working_now row (runState, #1192) sits on one role orb. A named role keeps its
// own orb; an office name ("Reviewer", "Developer (fix round)") goes to the orb that does that job, in the group
// roleDept gives it; any other name a group knows goes to that group's first orb; a name no group knows goes to
// OPERATIONS' delivery lead, marked "no matching role" (officeCounts keeps it under "other").
const WORKER_ORB={"developer":"backend-developer","builder":"backend-developer","developer-(fix-round)":"bug-fix-engineer","conflict-fixer":"bug-fix-engineer",
 "reviewer":"code-reviewer","re-checker":"qa-tester","designer":"ui-designer","lessons-writer":"technical-writer","pm":"product-manager",
 "coo":"chief-operating-officer","manager":"engineering-manager","merge-helper":"release-manager","triage":"delivery-lead","ideas-scout":"head-of-growth"};
const DEPT_ORB={"ENGINEERING":"backend-developer","QUALITY":"code-reviewer","OPERATIONS":"delivery-lead","PRODUCT & DESIGN":"product-manager","GROWTH":"head-of-growth"};
const UNMATCHED_ORB="delivery-lead";
// No model field in the data: the office default (developers Sonnet; reviewers and the approver Opus), an ESTIMATE.
const workerModel=role=>/review|re-checker|approver/i.test(String(role||""))?"Opus":"Sonnet";
// data.json's "minutes" is a huge number for jobs that haven't started: anything over 10000 (or missing) shows as "—"
const jobMinutes=w=>{const v=w&&w.minutes;if(v===null||v===undefined||v===""||typeof v==="boolean")return null;const m=Number(v);return Number.isFinite(m)&&m>=0&&m<=10000?Math.round(m):null};
const minText=m=>m===null?"—":m<60?m+" min":Math.floor(m/60)+" h "+(m%60)+" min";
function mapWorkers(D){const list=[];
 ((D&&D.working_now)||[]).forEach((w,i)=>{const st=runState(w);if(!st)return;const s=slug(w.role);
  let orb=ROLE_GROUP[s]?s:WORKER_ORB[s],fb=false;
  if(!orb){const grp=roleDept(w.role);if(grp)orb=DEPT_ORB[grp];else{orb=UNMATCHED_ORB;fb=true}}
  list.push({w,i,k:list.length,st,orb,dept:ROLE_GROUP[orb],fb,model:workerModel(w.role),mins:jobMinutes(w)})});
 const oc=officeCounts(D);return{list,placed:list.length,expected:oc.working+oc.waiting}}
// working first, then by ticket number, then in the data's order
const workerOrder=(a,b)=>(a.st==="w"?0:1)-(b.st==="w"?0:1)||num(a.w.ref)-num(b.w.ref)||a.i-b.i;

// A role with workers on its orb is working when one of them runs, else waiting. Otherwise a lit role (working(),
// #1178, named on a ticket) is waiting, and the rest are idle.
function roleState(j){
 if(!DATA)return"d";
 if(j.work.some(x=>x.st==="w"))return"w";
 return j.work.length||LIT.roles.has(j.role)?"q":"d"}
// With office data the WORKING / WAITING totals are officeTotals' jobs and each group's are officeCounts' (generic names
// like "Reviewer" count in their group); IDLE is the roles with nothing on. Without data: the mockup's example roles.
let ALL={w:0,q:0,d:0},ALL_EST=false,MAPW={list:[],placed:0,expected:0},OFF={};
// hq-extra.json's off_workflows (#1197) -> {group: [workflow file, ...]}; old data without it, or odd entries, give {}
function offGroups(X){const o={};if(!X||!Array.isArray(X.off_workflows))return o;
 X.off_workflows.forEach(e=>{if(e&&typeof e.workflow==="string"&&/^[\w.-]{1,60}$/.test(e.workflow)&&typeof e.group==="string"&&RG.some(r=>r[0]===e.group))(o[e.group]=o[e.group]||[]).push(e.workflow)});return o}
// a group shows OFF when nothing in it works or waits and a timer that feeds it is off
function mapStates(){ALL={w:0,q:0,d:0};ALL_EST=false;const oc=officeCounts(DATA),byRole={};
 DEPTS.forEach(d=>d.jobs.forEach(j=>{j.work=[];byRole[j.role]=j}));
 MAPW=mapWorkers(DATA||{working_now:MAP_EX_ROWS});
 MAPW.list.forEach(it=>{it.job=byRole[it.orb];it.job.work.push(it)});
 DEPTS.forEach(d=>d.jobs.forEach(j=>j.work.sort(workerOrder)));
 if(MAPW.placed!==MAPW.expected&&typeof console!=="undefined")console.error("HQ MAP placed "+MAPW.placed+" of "+MAPW.expected+" jobs");
 DEPTS.forEach(d=>{d.cnt={w:0,q:0,d:0};d.jobs.forEach(j=>{j.st=DATA?roleState(j):(MAP_EX[j.role]||["d"])[0];d.cnt[j.st]++;ALL[j.st]++});
  if(DATA){const b=oc.byDept[d.n];d.cnt.w=b.w;d.cnt.q=b.q}
  d.off=d.cnt.w+d.cnt.q===0&&OFF[d.n]?OFF[d.n]:null});
 if(DATA){const t=officeTotals(DATA);ALL.w=t.working;ALL.q=t.waiting;ALL_EST=t.estimate}}
mapStates();
function mapHud(){const hud=$("mp-hud");if(!hud)return;const st=officeState();
 hud.innerHTML='HQ · MAP<br><b>STATUS</b> '+(DATA&&{paused:"PAUSED",busy:"WORKING"}[st]||"OPERATIONAL")+'<br><b>OFFICE</b> '+Object.keys(ROLE_GROUP).length+' ROLES · '+RG.length+' GROUPS'
  +'<br><span class="dw">● '+ALL.w+' WORKING</span> · <span class="dq">● '+ALL.q+' WAITING</span>'+estTag({estimate:ALL_EST})+' · <span class="dd" title="roles with nothing on; WORKING and WAITING count jobs">● '+ALL.d+' IDLE ROLES</span><br>'
  +(DATA?'<b>DATA</b> OFFICE · '+esc(agoText(ageMin(DATA.generated_at)).toUpperCase())+(failed?" · LAST COPY":""):'<span class="mp-ex">EXAMPLE DATA</span>');
 $("mp-core").textContent="ARVEX · "+CORE[st]}
function mapClock(){const c=$("mp-clock"),d=new Date();if(c)c.textContent="LOCAL "+String(d.getHours()).padStart(2,"0")+":"+String(d.getMinutes()).padStart(2,"0")+(reduce?" · REDUCED MOTION":" · LIVE FX")}

function size(){dpr=Math.min(2,devicePixelRatio||1);W=innerWidth;H=innerHeight;cv.width=W*dpr;cv.height=H*dpr;g.setTransform(dpr,0,0,dpr,0,0);build();
 yF=Math.round(Math.min(H-28,hubs.cy+hubs.R*2.75));mpScene.style.setProperty("--fy",yF+"px");
 rf.width=Math.max(1,W*dpr);rf.height=Math.max(1,(H-yF)*dpr);
 if(focus>=0)setFocus(focus,true);kick()}
const STARS=[];
function build(){
 seed=7;nodes=[];hubs=[];const R=Math.min(W,H)*(W<600?.17:.135),cx=W/2,cy=H/2+10,N=DEPTS.length;
 // Wide screens: stretch the tree sideways to use the empty space; phones keep v13's shape.
 const KX=W>=900?Math.max(1,Math.min(2.4,(W*.44)/(R*2.9))):1;
 hubs.cx=cx;hubs.cy=cy;hubs.R=R;hubs.kx=KX;
 DEPTS.forEach((d,i)=>{const a=-Math.PI/2+i*2*Math.PI/N,hx=cx+Math.cos(a)*R*1.45*KX,hy=cy+Math.sin(a)*R*1.45;
  const hub={d,i,x:hx,y:hy,lx:Math.max(52,Math.min(W-52,cx+Math.cos(a)*R*(W<600?2.45:2.9)*KX)),ly:cy+Math.sin(a)*R*2.55,exW:0,exT0:-1e9};hubs.push(hub);
  const m=d.jobs.length;d.jobs.forEach((j,k)=>{const sp=1.9,aa=a-sp/2+sp*(k+.5)/m,len=R*(.6+rnd()*.8);
   const n={j,hub,x:hx+Math.cos(aa)*len*(1+(KX-1)*.6),y:hy+Math.sin(aa)*len*.95,ph:rnd()};nodes.push(n);
   if(rnd()<.6){nodes.push({j:null,hub,par:n,x:n.x+Math.cos(aa+rnd()-.5)*R*.35,y:n.y+Math.sin(aa+rnd()-.5)*R*.35,ph:rnd()})}})});
 STARS.length=0;for(let i=0;i<90;i++)STARS.push({x:(i*977)%Math.max(1,W),y:(i*613)%Math.max(1,H*.9),p:rnd()*6.28,s:.6+rnd()*1.1});
 // a resize rebuilds every hub: keep the hovered or hand-picked group lit by pointing at its new hub (#1216)
 if(hover&&hover.hub){const h=hubs.find(x=>x.i===hover.hub.i);hover=h?{hub:h}:null}}
function col(c,a){return c+Math.round(Math.max(0,Math.min(1,a))*255).toString(16).padStart(2,"0")}
// parallax: the tree sits at depth 1, the face a little further back, stars far back
const pm={x:0,y:0},mt={x:0,y:0};let mouseSeen=false;
function T(x,y,dp){dp=dp===undefined?1:dp;return[(x-W/2-cam.x)*zoom+W/2+pm.x*14*dp,(y-H/2-cam.y)*zoom+H/2+pm.y*9*dp]}
const ease=r=>r<.5?4*r*r*r:1-Math.pow(-2*r+2,3)/2;   // the CARDS easing

// glass orb for a role
const RGB={w:"200,245,255",q:"255,201,107",d:"127,228,255"};
function orb(x,y,r,st,dim,ph,big){
 const pulse=st==="w"?(.5+.5*Math.sin(FT*3.6+ph*6.28)):st==="q"?(.5+.5*Math.sin(FT*1.4+ph*6.28)):0;
 const a=st==="d"?.42*dim:dim;
 g.globalCompositeOperation="lighter";
 if(st!=="d"){const hr=r*(big?2.3:3.4)+r*(st==="w"?1.6:.7)*pulse,hg=g.createRadialGradient(x,y,r*.6,x,y,hr);
  hg.addColorStop(0,"rgba("+RGB[st]+","+((st==="w"?.55:.38)*dim)+")");hg.addColorStop(1,"rgba("+RGB[st]+",0)");g.fillStyle=hg;g.beginPath();g.arc(x,y,hr,0,6.283);g.fill();
  if(st==="w"){g.strokeStyle="rgba(200,245,255,"+(.5*(1-pulse)*dim)+")";g.lineWidth=1;g.beginPath();g.arc(x,y,r*(1.6+pulse*1.6),0,6.283);g.stroke()}}
 g.globalCompositeOperation="source-over";
 const bg=g.createRadialGradient(x-r*.35,y-r*.4,r*.1,x,y,r);
 if(st==="w"){bg.addColorStop(0,"rgba(255,255,255,"+a+")");bg.addColorStop(.45,"rgba(190,245,255,"+.95*a+")");bg.addColorStop(1,"rgba(60,160,230,"+.85*a+")")}
 else if(st==="q"){bg.addColorStop(0,"rgba(255,248,225,"+a+")");bg.addColorStop(.5,"rgba(255,205,120,"+.95*a+")");bg.addColorStop(1,"rgba(170,105,30,"+.85*a+")")}
 else{bg.addColorStop(0,"rgba(220,245,255,"+a+")");bg.addColorStop(.5,"rgba(127,200,255,"+.6*a+")");bg.addColorStop(1,"rgba(20,70,140,"+.7*a+")")}
 g.fillStyle=bg;g.beginPath();g.arc(x,y,r,0,6.283);g.fill();
 g.strokeStyle="rgba(220,245,255,"+(.75*a)+")";g.lineWidth=big?1.2:.8;g.stroke();
 if(big){g.fillStyle="rgba(255,255,255,"+.55*a+")";g.beginPath();g.ellipse(x-r*.3,y-r*.45,r*.35,r*.16,-.5,0,6.283);g.fill()}}

// the frame loop runs only while MAP shows (and stops when motion is reduced and nothing moves)
let FT=0,raf=0,running=false,DT=0,lastT=0,PICK=[];
function kick(){if(!running&&cv){running=true;raf=requestAnimationFrame(frame)}}
function frame(now){
 if(!W||cv.style.display==="none"){running=false;return}
 if(!reduce){FT=now/1000;DT=lastT?Math.min(.05,(now-lastT)/1000):0;lastT=now}
 if(tw){const r=tw.d?Math.min(1,(now-tw.t0)/tw.d):1,e=ease(r);zoom=tw.z0+(tw.z1-tw.z0)*e;cam.x=tw.c0.x+(tw.c1.x-tw.c0.x)*e;cam.y=tw.c0.y+(tw.c1.y-tw.c0.y)*e;if(r>=1)tw=null}
 if(!reduce){pm.x+=(mt.x-pm.x)*.05;pm.y+=(mt.y-pm.y)*.05;if(!mouseSeen){mt.x=Math.sin(now/5200)*.5;mt.y=Math.sin(now/6800)*.35}}
 g.setTransform(dpr,0,0,dpr,0,0);g.globalAlpha=1;g.globalCompositeOperation="source-over";g.clearRect(0,0,W,H);
 for(const s of STARS){const tw2=reduce?.6:.45+.4*Math.sin(FT*1.3+s.p);g.fillStyle="rgba(190,235,255,"+(.35*tw2)+")";g.fillRect(s.x+pm.x*3,s.y+pm.y*2,s.s,s.s)}
 // ARVEX face, a little further back; skipped while the window has no real size yet
 const[bx,by]=T(hubs.cx,hubs.cy,.55);faceXY=[bx,by];
 const fR=hubs.R*zoom*(W<600?1:1.15);if(fR>12)drawFace(bx,by,fR);
 PICK=[];hubs.forEach(h=>drawHub(h));
 // slow light sweep across the scene, like the CARDS glass
 if(!reduce){const p=((FT%11)/11)*1.8-.4,sx=p*(W+H);const lg=g.createLinearGradient(sx-H*.5-160,0,sx-H*.5+160,H*.3);
  lg.addColorStop(0,"rgba(180,230,255,0)");lg.addColorStop(.5,"rgba(180,230,255,.045)");lg.addColorStop(1,"rgba(180,230,255,0)");
  g.globalCompositeOperation="lighter";g.fillStyle=lg;g.fillRect(0,0,W,yF);g.globalCompositeOperation="source-over"}
 // soft reflection of the tree on the floor
 const ra=Math.max(0,1-(zoom-1)/.7);
 if(ra>0.01&&rf.height>2){rfg.setTransform(1,0,0,1,0,0);rfg.globalCompositeOperation="source-over";rfg.clearRect(0,0,rf.width,rf.height);
  const k=.5;rfg.setTransform(1,0,0,-k,0,k*yF*dpr);try{rfg.filter="blur("+(1.5*dpr)+"px)"}catch(e){/* no canvas filters: sharp reflection */}rfg.drawImage(cv,0,0);rfg.filter="none";
  rfg.setTransform(1,0,0,1,0,0);rfg.globalCompositeOperation="destination-in";const fg=rfg.createLinearGradient(0,0,0,rf.height);
  fg.addColorStop(0,"rgba(0,0,0,.34)");fg.addColorStop(.55,"rgba(0,0,0,.08)");fg.addColorStop(1,"rgba(0,0,0,0)");rfg.fillStyle=fg;rfg.fillRect(0,0,rf.width,rf.height);
  g.globalAlpha=ra;g.drawImage(rf,0,yF,W,H-yF);g.globalAlpha=1}
 // floor follows the parallax the other way, grid drifts slowly
 mpScene.style.setProperty("--fx",(-pm.x*30).toFixed(1)+"px");if(!reduce)mpScene.style.setProperty("--fp",((now/60)%80).toFixed(1)+"px");
 if(tipFor)placeTip();
 if(!reduce||tw)raf=requestAnimationFrame(frame);else running=false}
