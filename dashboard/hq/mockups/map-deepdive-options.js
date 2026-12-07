"use strict";

/* ---------- the 37 staff roles from v13, same 5 groups and order ---------- */
const RG=[["ENGINEERING","code · voice · AI · bugs","#5eead4",["backend-developer","frontend-developer","ios-developer","ai-engineer","ml-engineer","voice-engineer","automation-engineer","integrations-engineer","bug-fix-engineer"]],
 ["QUALITY","tests · review · approval","#9be28b",["qa-tester","mobile-qa-tester","code-reviewer","approver","security-reviewer","accessibility-specialist","performance-engineer"]],
 ["OPERATIONS","release · reliability · delivery","#7cc4ff",["devops-engineer","reliability-engineer","release-manager","delivery-lead","chief-operating-officer","engineering-manager"]],
 ["PRODUCT & DESIGN","plans · design · docs","#b79cff",["product-manager","solution-architect","tech-lead","ui-designer","prototyper","conversation-designer","technical-writer"]],
 ["GROWTH","marketing · sales · money","#f4d35e",["head-of-growth","marketing-manager","content-creator","copywriter","seo-listing-specialist","sales-proposal-writer","finance-pricing-analyst","customer-success"]]];
/* Generic snapshot roles -> a named role orb (rule from ticket #1192/#1193). Anything else: by name, else OPERATIONS. */
const ALIAS={"Developer":"backend-developer","Builder":"backend-developer","Developer (fix round)":"bug-fix-engineer",
 "Reviewer":"code-reviewer","Code reviewer":"code-reviewer","Security reviewer":"security-reviewer","QA tester":"qa-tester","Re-checker":"qa-tester","Approver":"approver","Designer":"ui-designer"};
const FALLBACK="delivery-lead";
/* no model field in the data: office default, shown as ESTIMATE */
const OPUS=new Set(["Reviewer","Code reviewer","Security reviewer","Re-checker","Approver"]);
const ST={w:"WORKING",q:"WAITING",d:"IDLE"};
const BRAIN=["Standing rules (earning first, tickets always, fill all, he only submits)","Project memory: status, ids, lists","Current laptop and Melbourne time (AEDT)","Brand: ARVEX, British male voice, holographic particle face","Runsheets and VERIFY steps"];

const ROLES={};
const DEPTS=RG.map(r=>{const d={n:r[0],sub:r[1],c:r[2]};d.jobs=r[3].map((id,k)=>{const j={id,name:id.replace(/-/g," "),dept:d,k,work:[],st:"d"};ROLES[id]=j;return j});return d});
let s0=11;const prnd=()=>(s0=(s0*16807)%2147483647)/2147483647;
const WK=SNAP.rows.map((r,i)=>{const slug=r.role.toLowerCase().replace(/[^a-z0-9]+/g,"-").replace(/^-|-$/g,"");
 let id=ALIAS[r.role]||slug,fb=false;if(!ROLES[id]){id=FALLBACK;fb=true}
 const role=ROLES[id],st=r.status==="in_progress"?"w":"q";   // working = in_progress; waiting = queued/requested/pending
 const it={r,i,st,role,dept:role.dept,fb,model:OPUS.has(r.role)?"Opus":"Sonnet",ph:prnd(),sx:0,sy:0,known:/^(in_progress|queued|requested|pending)$/.test(r.status)};
 role.work.push(it);return it});
const STORD=s=>s==="w"?0:1;
DEPTS.forEach(d=>{d.cnt={w:0,q:0};d.idle=0;d.jobs.forEach(j=>{j.work.sort((a,b)=>STORD(a.st)-STORD(b.st)||a.r.ref-b.r.ref||a.i-b.i);
 j.st=j.work.some(x=>x.st==="w")?"w":j.work.length?"q":"d";j.work.forEach(x=>d.cnt[x.st]++);if(!j.work.length)d.idle++})});
const ALL={w:0,q:0,idle:0,roles:0};DEPTS.forEach(d=>{ALL.w+=d.cnt.w;ALL.q+=d.cnt.q;ALL.idle+=d.idle;ALL.roles+=d.jobs.length});
const PLACED=DEPTS.reduce((a,d)=>a+d.jobs.reduce((b,j)=>b+j.work.length,0),0);
const $=id=>document.getElementById(id);
const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
$("hudSnap").textContent=(SNAP.generated||SNAP.generated_at).toUpperCase();
$("hudNow").innerHTML='<span class="dw">● '+ALL.w+' WORKING</span> · <span class="dq">● '+ALL.q+' WAITING</span> · '+PLACED+' JOBS';
$("hudRoles").innerHTML='<b>ROLES</b> '+ALL.roles+' · <span class="dd">'+ALL.idle+' IDLE</span>';
const reduce=matchMedia("(prefers-reduced-motion: reduce)").matches;

/* ---------- options ---------- */
const OPT={A:["SWARM","Option A · Swarm: every job is a particle orbiting its role (bright and fast = working, dim and slow = waiting) · click a group, then a particle · Esc or empty space goes back"],
 B:["BRANCHES","Option B · Branches: every job is a leaf on its role's branch, labelled with its ticket · click a group to fan them out, a role to zoom closer, a leaf for details · Esc goes back"],
 C:["DRAWER","Option C · Deep-dive drawer: click a group to open the list of every worker in it · hover a row to light its orb, click it for details · Esc goes back"]};
let MODE="A";try{const m=(location.hash||"").slice(1).toUpperCase();if(OPT[m])MODE=m}catch(e){}
function setMode(m){MODE=m;document.querySelectorAll("#opts button").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.m===m)));
 $("hudOpt").textContent=m+" · "+OPT[m][0];$("hint").textContent=OPT[m][1];closeP(true);closeDrawer();hiRole=null;tip(null);setFocus(-1,true);
 try{history.replaceState(null,"","#"+m)}catch(e){}kick()}
document.querySelectorAll("#opts button").forEach(b=>b.onclick=()=>setMode(b.dataset.m));

/* ---------- layout: v13 build(), unchanged positions; plus leaf positions for option B ---------- */
let seed=7;const rnd=()=>(seed=(seed*16807)%2147483647)/2147483647;
const cv=$("cv"),g=cv.getContext("2d");let W,H,dpr;
const rf=document.createElement("canvas"),rg=rf.getContext("2d");
let nodes=[],hubs=[],focus=-1,zoom=1,cam={x:0,y:0},hover=null,yF=0,tw=null,hiRole=null,roleZoom=null;
const NODE=new Map();
function size(){dpr=Math.min(2,devicePixelRatio||1);W=innerWidth;H=innerHeight;cv.width=W*dpr;cv.height=H*dpr;g.setTransform(dpr,0,0,dpr,0,0);build();
 yF=Math.round(Math.min(H-28,hubs.cy+hubs.R*2.75));document.documentElement.style.setProperty("--fy",yF+"px");
 rf.width=Math.max(1,W*dpr);rf.height=Math.max(1,(H-yF)*dpr);
 setFocus(focus,true);kick()}
function build(){
 seed=7;nodes=[];hubs=[];NODE.clear();const R=Math.min(W,H)*(W<600?.17:.135),cx=W/2,cy=H/2+10,N=DEPTS.length;
 const KX=W>=900?Math.max(1,Math.min(2.4,(W*.44)/(R*2.9))):1;
 hubs.cx=cx;hubs.cy=cy;hubs.R=R;hubs.kx=KX;
 DEPTS.forEach((d,i)=>{const a=-Math.PI/2+i*2*Math.PI/N,hx=cx+Math.cos(a)*R*1.45*KX,hy=cy+Math.sin(a)*R*1.45;
  const hub={d,i,x:hx,y:hy,lx:Math.max(52,Math.min(W-52,cx+Math.cos(a)*R*(W<600?2.45:2.9)*KX)),ly:cy+Math.sin(a)*R*2.55,exW:0,exT0:-1e9};hubs.push(hub);
  const m=d.jobs.length;d.jobs.forEach((j,k)=>{const sp=1.9,aa=a-sp/2+sp*(k+.5)/m,len=R*(.6+rnd()*.8);
   const n={j,hub,aa,x:hx+Math.cos(aa)*len*(1+(KX-1)*.6),y:hy+Math.sin(aa)*len*.95,ph:rnd()};nodes.push(n);NODE.set(j,n);
   if(rnd()<.6){nodes.push({j:null,hub,par:n,x:n.x+Math.cos(aa+rnd()-.5)*R*.35,y:n.y+Math.sin(aa+rnd()-.5)*R*.35,ph:rnd()})}
   // option B: leaves on fanned rings, wider and fuller further out
   n.leaves=[];let k2=0,ring=0;const wm=j.work.length;
   while(k2<wm){const rr=R*(.26+.15*ring),spr=Math.min(2.6,1.2+ring*.35),cap=Math.max(3,Math.floor(spr*rr/(R*.095))),c=Math.min(cap,wm-k2);
    for(let q=0;q<c;q++){const la=aa-spr/2+spr*(q+.5)/c;n.leaves.push({it:j.work[k2+q],idx:k2+q,x:n.x+Math.cos(la)*rr,y:n.y+Math.sin(la)*rr})}k2+=c;ring++}})});
 hubs.forEach(h=>h.mine=nodes.filter(n=>n.hub===h));
 STARS.length=0;for(let i=0;i<90;i++)STARS.push({x:(i*977)%W,y:(i*613)%Math.max(1,H*.9),p:rnd()*6.28,s:.6+rnd()*1.1})}
const STARS=[];
function col(c,a){return c+Math.round(Math.max(0,Math.min(1,a))*255).toString(16).padStart(2,"0")}
const pm={x:0,y:0},mt={x:0,y:0};
function T(x,y,dp){dp=dp===undefined?1:dp;return[(x-W/2-cam.x)*zoom+W/2+pm.x*14*dp,(y-H/2-cam.y)*zoom+H/2+pm.y*9*dp]}
const ease=r=>r<.5?4*r*r*r:1-Math.pow(-2*r+2,3)/2;   // the CARDS easing
const clamp=v=>v<0?0:v>1?1:(v||0);

/* ---------- staggered expand / collapse of a group's workers ---------- */
const DUR=560;
function exP(h,k,m){if(reduce)return h.exW;const t=performance.now()-h.exT0,st=Math.min(40,700/Math.max(1,m));
 if(h.exW)return ease(clamp((t-k*st)/DUR));return 1-ease(clamp((t-(m-1-k)*st*.5)/(DUR*.75)))}

/* ---------- glass orb for a role (from the base) ---------- */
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
function badge(x,y,n,st,dim,big,sc){if(!n)return;const r=(big?8.5:5.6)*sc;
 g.fillStyle="rgba(4,20,40,"+.88*dim+")";g.beginPath();g.arc(x,y,r,0,6.283);g.fill();
 g.strokeStyle=st==="w"?"rgba(200,245,255,"+dim+")":"rgba(255,201,107,"+dim+")";g.lineWidth=1;g.stroke();
 g.fillStyle="rgba(255,255,255,"+dim+")";g.font="700 "+((big?9.5:7)*sc).toFixed(1)+"px Consolas,monospace";g.textAlign="center";g.textBaseline="middle";g.fillText(String(n),x,y+.5);g.textBaseline="alphabetic"}

/* ---------- draw ---------- */
let FT=0,raf=0,running=false,need=true,PICK=[],DT=0,lastT=0,nearRole=null;
function kick(){need=true;if(!running){running=true;raf=requestAnimationFrame(frame)}}
function frame(now){
 if(!reduce){FT=now/1000;DT=lastT?Math.min(.05,(now-lastT)/1000):0;lastT=now}
 if(tw){const r=tw.d?Math.min(1,(now-tw.t0)/tw.d):1,e=ease(r);zoom=tw.z0+(tw.z1-tw.z0)*e;cam.x=tw.c0.x+(tw.c1.x-tw.c0.x)*e;cam.y=tw.c0.y+(tw.c1.y-tw.c0.y)*e;if(r>=1)tw=null}
 if(!reduce){pm.x+=(mt.x-pm.x)*.05;pm.y+=(mt.y-pm.y)*.05;if(!mouseSeen){mt.x=Math.sin(now/5200)*.5;mt.y=Math.sin(now/6800)*.35}}
 g.setTransform(dpr,0,0,dpr,0,0);g.globalAlpha=1;g.globalCompositeOperation="source-over";g.clearRect(0,0,W,H);
 for(const s of STARS){const tw2=reduce?.6:.45+.4*Math.sin(FT*1.3+s.p);g.fillStyle="rgba(190,235,255,"+(.35*tw2)+")";g.fillRect(s.x+pm.x*3,s.y+pm.y*2,s.s,s.s)}
 const[bx,by]=T(hubs.cx,hubs.cy,.55);faceXY=[bx,by];
 const fR=hubs.R*zoom*(W<600?1:1.15);if(fR>12)drawFace(bx,by,fR);
 PICK=[];
 hubs.forEach(h=>drawHub(h));
 if(!reduce){const p=((FT%11)/11)*1.8-.4,sx=p*(W+H);const lg=g.createLinearGradient(sx-H*.5-160,0,sx-H*.5+160,H*.3);
  lg.addColorStop(0,"rgba(180,230,255,0)");lg.addColorStop(.5,"rgba(180,230,255,.045)");lg.addColorStop(1,"rgba(180,230,255,0)");
  g.globalCompositeOperation="lighter";g.fillStyle=lg;g.fillRect(0,0,W,yF);g.globalCompositeOperation="source-over"}
 const ra=Math.max(0,1-(zoom-1)/.7);
 if(ra>0.01&&rf.height>2){rg.setTransform(1,0,0,1,0,0);rg.globalCompositeOperation="source-over";rg.clearRect(0,0,rf.width,rf.height);
  const k=.5;rg.setTransform(1,0,0,-k,0,k*yF*dpr);try{rg.filter="blur("+(1.5*dpr)+"px)"}catch(e){}rg.drawImage(cv,0,0);rg.filter="none";
  rg.setTransform(1,0,0,1,0,0);rg.globalCompositeOperation="destination-in";const fg=rg.createLinearGradient(0,0,0,rf.height);
  fg.addColorStop(0,"rgba(0,0,0,.34)");fg.addColorStop(.55,"rgba(0,0,0,.08)");fg.addColorStop(1,"rgba(0,0,0,0)");rg.fillStyle=fg;rg.fillRect(0,0,rf.width,rf.height);
  g.globalAlpha=ra;g.drawImage(rf,0,yF,W,H-yF);g.globalAlpha=1}
 const ds=document.documentElement.style;ds.setProperty("--fx",(-pm.x*30).toFixed(1)+"px");if(!reduce)ds.setProperty("--fp",((now/60)%80).toFixed(1)+"px");
 if(tipFor)placeTip();
 need=false;
 if(!reduce||tw||need)raf=requestAnimationFrame(frame);else running=false}

const SHELL=[6,10,14,18,22,26];
function shellOf(k){let s=0,c=0;while(k>=c+SHELL[s]){c+=SHELL[s];s++}return[s,k-c,SHELL[s]]}
function drawHub(h){
 const dim=focus>=0&&focus!==h.i?.25:1,hot=(hover&&hover.hub===h)||focus===h.i,c=h.d.c,big=focus===h.i;
 const[hx,hy]=T(h.x,h.y);
 h.mine.forEach(n=>{if(!n.j&&MODE==="B")return;   // option B: leaves replace the decorative satellites
  const p=n.par?T(n.par.x,n.par.y):[hx,hy],[x,y]=T(n.x,n.y),st=(n.j||n.par.j).st,sat=!n.j;
  const base=st==="w"?"200,245,255":st==="q"?"255,215,150":"127,228,255",la=(st==="d"?(hot?.4:.2):(hot?.75:.5))*(sat?.6:1)*dim;
  g.globalCompositeOperation="lighter";
  g.strokeStyle="rgba("+base+","+la*.22+")";g.lineWidth=(big&&!sat?7:4.5);g.beginPath();g.moveTo(p[0],p[1]);g.lineTo(x,y);g.stroke();
  g.strokeStyle="rgba("+base+","+la+")";g.lineWidth=big&&!sat?1.6:1;g.stroke();
  const sp=st==="w"?.7:.25,f=(FT*sp+n.ph)%1,tl=st==="w"?.22:.14,f0=Math.max(0,f-tl);
  const px=p[0]+(x-p[0])*f,py=p[1]+(y-p[1])*f,qx=p[0]+(x-p[0])*f0,qy=p[1]+(y-p[1])*f0;
  const cg=g.createLinearGradient(qx,qy,px,py);cg.addColorStop(0,"rgba("+base+",0)");cg.addColorStop(1,st==="d"?col(c,.85*dim):"rgba(255,255,255,"+(.95*dim)+")");
  g.strokeStyle=cg;g.lineWidth=st==="w"?2.4:1.8;g.lineCap="round";g.beginPath();g.moveTo(qx,qy);g.lineTo(px,py);g.stroke();g.lineCap="butt";
  g.globalCompositeOperation="source-over";
  const r=n.j?(big?15:3.6):2.2;
  if(n.j){
   if(MODE==="B")drawLeaves(n,h,x,y,r,dim,big);
   orb(x,y,r*(hot&&!big?1.15:1),st,dim,n.ph,big);
   if(big){g.textAlign="center";g.fillStyle="#04203a";g.font="700 11px sans-serif";g.fillText(n.j.name[0].toUpperCase(),x,y+4);
    g.fillStyle="#eefbff";g.font="600 11px 'Segoe UI',sans-serif";g.fillText(n.j.name,x,y+r+14);
    g.fillStyle=st==="w"?"#bff6ff":st==="q"?"#ffc96b":"rgba(159,243,255,.55)";g.font="9px Consolas,monospace";g.fillText(ST[st],x,y+r+26)}
   if(MODE==="A")drawSwarm(n,h,x,y,r,dim,big);
   if(MODE!=="A"&&n.j.work.length){const m=n.j.work.length,pp=exP(h,0,1),sc=1+.18*pp*(big?1:0);badge(x+r*.85+(big?5:3),y-r*.85-(big?5:3),m,st,dim,big,sc)}
   if(hiRole===n.j){const pr=reduce?.5:.5+.5*Math.sin(FT*5);g.strokeStyle="rgba(255,225,160,"+(.95*Math.max(dim,.6))+")";g.lineWidth=2;g.shadowColor="#ffe1a0";g.shadowBlur=12;
    g.beginPath();g.arc(x,y,r+6+pr*4,0,6.283);g.stroke();g.shadowBlur=0}}
  else{g.fillStyle="rgba(190,235,255,"+((hot?.7:.45)*dim*(st==="d"?.7:1))+")";g.beginPath();g.arc(x,y,r,0,6.28);g.fill()}
  n.sx=x;n.sy=y;n.sr=Math.max(r,9)});
 // group hub (base)
 const rr=14*Math.min(zoom,1.4);
 g.globalCompositeOperation="lighter";
 const hg=g.createRadialGradient(hx,hy,2,hx,hy,rr*2.6);hg.addColorStop(0,col(c,.35*dim));hg.addColorStop(1,col(c,0));g.fillStyle=hg;g.beginPath();g.arc(hx,hy,rr*2.6,0,6.283);g.fill();
 g.globalCompositeOperation="source-over";
 const gb=g.createRadialGradient(hx-rr*.4,hy-rr*.5,1,hx,hy,rr);gb.addColorStop(0,"rgba(200,240,255,"+.28*dim+")");gb.addColorStop(.6,col(c,.12*dim));gb.addColorStop(1,"rgba(8,35,80,"+.55*dim+")");
 g.fillStyle=gb;g.beginPath();g.arc(hx,hy,rr,0,6.283);g.fill();
 g.strokeStyle=col(c,.9*dim);g.lineWidth=1.5;g.stroke();
 g.strokeStyle="rgba(220,245,255,"+.35*dim+")";g.lineWidth=1;g.beginPath();g.arc(hx,hy,rr-3,0,6.283);g.stroke();
 g.setLineDash([2,5]);g.strokeStyle="rgba(127,228,255,"+.3*dim+")";g.beginPath();g.arc(hx,hy,rr+7,FT*.15,FT*.15+6.283);g.stroke();g.setLineDash([]);
 const sa=reduce?-.8:FT*.9+h.i*1.3;g.lineCap="round";
 for(let s=0;s<8;s++){g.strokeStyle="rgba(240,252,255,"+(.75*(s+1)/8*dim)+")";g.lineWidth=2;g.beginPath();g.arc(hx,hy,rr+3,sa+s*.1,sa+s*.1+.11);g.stroke()}
 g.lineCap="butt";
 g.fillStyle=col(c,dim);g.beginPath();g.arc(hx,hy,4,0,6.28);g.fill();
 g.fillStyle="rgba(255,255,255,"+.8*dim+")";g.beginPath();g.arc(hx,hy,1.6,0,6.28);g.fill();
 const[lx,ly]=T(h.lx,h.ly);g.textAlign="center";
 g.font=(hot?"600 ":"500 ")+Math.max(13,Math.min(W,H)*.022)*Math.min(zoom,1.3)+"px Cinzel,Georgia,serif";
 const txt=h.d.n.split("").join(" ");
 g.shadowColor=hot?c:"rgba(120,220,255,.9)";g.shadowBlur=14*dim;g.fillStyle=hot?c:col("#eefbff",.9*dim);g.fillText(txt,lx,ly);g.shadowBlur=0;
 g.fillStyle="rgba(159,243,255,"+.6*dim+")";g.font="10px Consolas,monospace";
 if(W>=600){g.fillText(h.d.sub,lx,ly+16)}
 const cn=h.d.cnt;g.font="9px Consolas,monospace";const yy=ly+(W>=600?30:15),nar=W<600,parts=[[nar?"●"+cn.w:cn.w+" WORKING","rgba(200,245,255,"+dim+")"],[nar?"●"+cn.q:cn.q+" WAITING","rgba(255,201,107,"+dim+")"],[nar?"○"+h.d.idle:h.d.idle+" IDLE ROLES","rgba(159,243,255,"+.5*dim+")"]];
 const sep="  ",wd=parts.map(p=>g.measureText(p[0]).width),tot=wd.reduce((a,b)=>a+b,0)+g.measureText(sep).width*2;let xx=Math.max(6,Math.min(W-6-tot,lx-tot/2));g.textAlign="left";
 parts.forEach((p,k)=>{g.fillStyle=p[1];g.fillText(p[0],xx,yy);xx+=wd[k]+g.measureText(sep).width});g.textAlign="center";
 h.sx=hx;h.sy=hy;h.slx=lx;h.sly=ly}

