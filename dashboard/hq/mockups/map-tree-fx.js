"use strict";
/* ---------- EXAMPLE DATA: the 37 staff roles from v13, in the same 5 groups and order ---------- */
const RG=[["ENGINEERING","code · voice · AI · bugs","#5eead4",["backend-developer","frontend-developer","ios-developer","ai-engineer","ml-engineer","voice-engineer","automation-engineer","integrations-engineer","bug-fix-engineer"]],
 ["QUALITY","tests · review · approval","#9be28b",["qa-tester","mobile-qa-tester","code-reviewer","approver","security-reviewer","accessibility-specialist","performance-engineer"]],
 ["OPERATIONS","release · reliability · delivery","#7cc4ff",["devops-engineer","reliability-engineer","release-manager","delivery-lead","chief-operating-officer","engineering-manager"]],
 ["PRODUCT & DESIGN","plans · design · docs","#b79cff",["product-manager","solution-architect","tech-lead","ui-designer","prototyper","conversation-designer","technical-writer"]],
 ["GROWTH","marketing · sales · money","#f4d35e",["head-of-growth","marketing-manager","content-creator","copywriter","seo-listing-specialist","sales-proposal-writer","finance-pricing-analyst","customer-success"]]];
// EXAMPLE DATA: who is working (w) or waiting (q) right now; every other role is idle (dimmed, always shown)
const NOW={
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
const LAD={led:"A person does it; Claude gives drafts and checks.",assisted:"Claude does the work and fills the forms; Dilshan reviews and presses Submit.",auto:"Runs by itself from a runsheet, with a VERIFY step at the end."};
const LADN={led:"HUMAN-LED",assisted:"HUMAN-ASSISTED",auto:"FULLY AUTONOMOUS"};
const BRAIN=["Standing rules (earning first, tickets always, fill all, he only submits)","Project memory: status, ids, lists","Current laptop and Melbourne time (AEDT)","Brand: ARVEX, British male voice, holographic particle face","Earnings forecasts: worst / likely / best, marked ESTIMATE","Runsheets and VERIFY steps"];
const ST={w:"WORKING",q:"WAITING",d:"IDLE"};
const DEPTS=RG.map((r,i)=>{const d={n:r[0],sub:r[1],c:r[2]};
 d.jobs=r[3].map((id,k)=>{const x=NOW[id]||["d","",(k%3?"0 tickets":"no ticket"),(2+((i*7+k*5)%20))+" h ago"];
  return {id,name:id.replace(/-/g," "),dept:d,k,st:x[0],task:x[1],load:x[2],last:x[3],level:["led","assisted","auto"][(i+k)%3],status:"Not started"}});
 d.cnt={w:0,q:0,d:0};d.jobs.forEach(j=>d.cnt[j.st]++);return d});
const ALL={w:0,q:0,d:0};DEPTS.forEach(d=>{ALL.w+=d.cnt.w;ALL.q+=d.cnt.q;ALL.d+=d.cnt.d});
const $=id=>document.getElementById(id);
const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
$("hudNow").innerHTML='<span class="dw">● '+ALL.w+' WORKING</span> · <span class="dq">● '+ALL.q+' WAITING</span> · <span class="dd">● '+ALL.d+' IDLE</span>';
const reduce=matchMedia("(prefers-reduced-motion: reduce)").matches;

/* ---------- layout: copied from v13 build(), unchanged positions ---------- */
let seed=7;const rnd=()=>(seed=(seed*16807)%2147483647)/2147483647;
const cv=$("cv"),g=cv.getContext("2d");let W,H,dpr;
const rf=document.createElement("canvas"),rg=rf.getContext("2d");
let nodes=[],hubs=[],focus=-1,zoom=1,cam={x:0,y:0},hover=null,yF=0,tw=null;
function size(){dpr=Math.min(2,devicePixelRatio||1);W=innerWidth;H=innerHeight;cv.width=W*dpr;cv.height=H*dpr;g.setTransform(dpr,0,0,dpr,0,0);build();
 yF=Math.round(Math.min(H-28,hubs.cy+hubs.R*2.75));document.documentElement.style.setProperty("--fy",yF+"px");
 rf.width=Math.max(1,W*dpr);rf.height=Math.max(1,(H-yF)*dpr);
 if(focus>=0)setFocus(focus,true);kick()}
function build(){
 seed=7;nodes=[];hubs=[];const R=Math.min(W,H)*(W<600?.17:.135),cx=W/2,cy=H/2+10,N=DEPTS.length;
 // Wide screens (Dilshan, 2 Nov): stretch the tree sideways to use the empty space; phones keep v13's shape.
 const KX=W>=900?Math.max(1,Math.min(2.4,(W*.44)/(R*2.9))):1;
 hubs.cx=cx;hubs.cy=cy;hubs.R=R;hubs.kx=KX;
 DEPTS.forEach((d,i)=>{const a=-Math.PI/2+i*2*Math.PI/N,hx=cx+Math.cos(a)*R*1.45*KX,hy=cy+Math.sin(a)*R*1.45;
  const hub={d,i,x:hx,y:hy,lx:Math.max(52,Math.min(W-52,cx+Math.cos(a)*R*(W<600?2.45:2.9)*KX)),ly:cy+Math.sin(a)*R*2.55};hubs.push(hub);
  const m=d.jobs.length;d.jobs.forEach((j,k)=>{const sp=1.9,aa=a-sp/2+sp*(k+.5)/m,len=R*(.6+rnd()*.8);
   const n={j,hub,x:hx+Math.cos(aa)*len*(1+(KX-1)*.6),y:hy+Math.sin(aa)*len*.95,ph:rnd()};nodes.push(n);
   if(rnd()<.6){nodes.push({j:null,hub,par:n,x:n.x+Math.cos(aa+rnd()-.5)*R*.35,y:n.y+Math.sin(aa+rnd()-.5)*R*.35,ph:rnd()})}})});
 STARS.length=0;for(let i=0;i<90;i++)STARS.push({x:(i*977)%W,y:(i*613)%Math.max(1,yFguess()),p:rnd()*6.28,s:.6+rnd()*1.1})}
const STARS=[];function yFguess(){return H*.9}
function col(c,a){return c+Math.round(Math.max(0,Math.min(1,a))*255).toString(16).padStart(2,"0")}
/* parallax: the tree sits at depth 1, the face a little further back, stars far back */
const pm={x:0,y:0},mt={x:0,y:0};
function T(x,y,dp){dp=dp===undefined?1:dp;return[(x-W/2-cam.x)*zoom+W/2+pm.x*14*dp,(y-H/2-cam.y)*zoom+H/2+pm.y*9*dp]}
const ease=r=>r<.5?4*r*r*r:1-Math.pow(-2*r+2,3)/2;   // the CARDS easing

/* ---------- glass orb for a role ---------- */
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

/* ---------- draw ---------- */
let FT=0,raf=0,running=false,need=true,lastNow=0;
function kick(){need=true;if(!running){running=true;raf=requestAnimationFrame(frame)}}
function frame(now){
 if(!reduce)FT=now/1000;
 if(tw){const r=tw.d?Math.min(1,(now-tw.t0)/tw.d):1,e=ease(r);zoom=tw.z0+(tw.z1-tw.z0)*e;cam.x=tw.c0.x+(tw.c1.x-tw.c0.x)*e;cam.y=tw.c0.y+(tw.c1.y-tw.c0.y)*e;if(r>=1)tw=null}
 if(!reduce){pm.x+=(mt.x-pm.x)*.05;pm.y+=(mt.y-pm.y)*.05;if(!mouseSeen){mt.x=Math.sin(now/5200)*.5;mt.y=Math.sin(now/6800)*.35}}
 g.setTransform(dpr,0,0,dpr,0,0);g.globalAlpha=1;g.globalCompositeOperation="source-over";g.clearRect(0,0,W,H);
 // stars, far back
 for(const s of STARS){const tw2=reduce?.6:.45+.4*Math.sin(FT*1.3+s.p);g.fillStyle="rgba(190,235,255,"+(.35*tw2)+")";g.fillRect(s.x+pm.x*3,s.y+pm.y*2,s.s,s.s)}
 // ARVEX face, as v13 draws it (a little further back)
 const[bx,by]=T(hubs.cx,hubs.cy,.55);faceXY=[bx,by];
 const fR=hubs.R*zoom*(W<600?1:1.15);if(fR>12)drawFace(bx,by,fR);   // skip while the window has no real size yet
 hubs.forEach(h=>drawHub(h));
 // slow light sweep across the scene, like the CARDS glass
 if(!reduce){const p=((FT%11)/11)*1.8-.4,sx=p*(W+H);const lg=g.createLinearGradient(sx-H*.5-160,0,sx-H*.5+160,H*.3);
  lg.addColorStop(0,"rgba(180,230,255,0)");lg.addColorStop(.5,"rgba(180,230,255,.045)");lg.addColorStop(1,"rgba(180,230,255,0)");
  g.globalCompositeOperation="lighter";g.fillStyle=lg;g.fillRect(0,0,W,yF);g.globalCompositeOperation="source-over"}
 // soft reflection of the tree on the floor
 const ra=Math.max(0,1-(zoom-1)/.7);
 if(ra>0.01&&rf.height>2){rg.setTransform(1,0,0,1,0,0);rg.globalCompositeOperation="source-over";rg.clearRect(0,0,rf.width,rf.height);
  const k=.5;rg.setTransform(1,0,0,-k,0,k*yF*dpr);try{rg.filter="blur("+(1.5*dpr)+"px)"}catch(e){}rg.drawImage(cv,0,0);rg.filter="none";
  rg.setTransform(1,0,0,1,0,0);rg.globalCompositeOperation="destination-in";const fg=rg.createLinearGradient(0,0,0,rf.height);
  fg.addColorStop(0,"rgba(0,0,0,.34)");fg.addColorStop(.55,"rgba(0,0,0,.08)");fg.addColorStop(1,"rgba(0,0,0,0)");rg.fillStyle=fg;rg.fillRect(0,0,rf.width,rf.height);
  g.globalAlpha=ra;g.drawImage(rf,0,yF,W,H-yF);g.globalAlpha=1}
 // floor follows the parallax the other way, grid drifts slowly
 const ds=document.documentElement.style;ds.setProperty("--fx",(-pm.x*30).toFixed(1)+"px");if(!reduce)ds.setProperty("--fp",((now/60)%80).toFixed(1)+"px");
 need=false;
 if(!reduce||tw||need)raf=requestAnimationFrame(frame);else running=false}

function drawHub(h){
 const dim=focus>=0&&focus!==h.i?.25:1,hot=(hover&&hover.hub===h)||focus===h.i,c=h.d.c,big=focus===h.i;
 const[hx,hy]=T(h.x,h.y);
 const mine=nodes.filter(n=>n.hub===h);
 // branch lines as light beams with travelling light pulses
 mine.forEach(n=>{const p=n.par?T(n.par.x,n.par.y):[hx,hy],[x,y]=T(n.x,n.y),st=(n.j||n.par.j).st,sat=!n.j;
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
  if(n.j){orb(x,y,r*(hot&&!big?1.15:1),st,dim,n.ph,big);
   if(big){g.textAlign="center";g.fillStyle="#04203a";g.font="700 11px sans-serif";g.fillText(n.j.name[0].toUpperCase(),x,y+4);
    g.fillStyle="#eefbff";g.font="600 11px 'Segoe UI',sans-serif";g.fillText(n.j.name,x,y+r+14);
    g.fillStyle=st==="w"?"#bff6ff":st==="q"?"#ffc96b":"rgba(159,243,255,.55)";g.font="9px Consolas,monospace";g.fillText(ST[st],x,y+r+26);
    if(n.j.status!=="Not started"){g.fillStyle=n.j.status==="Live"?"#9be28b":"#f9a88a";g.beginPath();g.arc(x+r+3,y-r+3,3.5,0,6.28);g.fill()}}}
  else{g.fillStyle="rgba(190,235,255,"+((hot?.7:.45)*dim*(st==="d"?.7:1))+")";g.beginPath();g.arc(x,y,r,0,6.28);g.fill()}
  n.sx=x;n.sy=y;n.sr=Math.max(r,9)});
 // group hub: glass ring with a slow light sweep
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
 // labels (v13 positions and font), with an icy glow
 const[lx,ly]=T(h.lx,h.ly);g.textAlign="center";
 g.font=(hot?"600 ":"500 ")+Math.max(13,Math.min(W,H)*.022)*Math.min(zoom,1.3)+"px Cinzel,Georgia,serif";
 const txt=h.d.n.split("").join(" ");
 g.shadowColor=hot?c:"rgba(120,220,255,.9)";g.shadowBlur=14*dim;g.fillStyle=hot?c:col("#eefbff",.9*dim);g.fillText(txt,lx,ly);g.shadowBlur=0;
 g.fillStyle="rgba(159,243,255,"+.6*dim+")";g.font="10px Consolas,monospace";
 if(W>=600){g.fillText(h.d.sub,lx,ly+16)}
 const cn=h.d.cnt;g.font="9px Consolas,monospace";const yy=ly+(W>=600?30:15),nar=W<600,parts=[[nar?"●"+cn.w:cn.w+" WORKING","rgba(200,245,255,"+dim+")"],[nar?"●"+cn.q:cn.q+" WAITING","rgba(255,201,107,"+dim+")"],[nar?"●"+cn.d:cn.d+" IDLE","rgba(159,243,255,"+.5*dim+")"]];
 const sep="  ",wd=parts.map(p=>g.measureText(p[0]).width),tot=wd.reduce((a,b)=>a+b,0)+g.measureText(sep).width*2;let xx=lx-tot/2;g.textAlign="left";
 parts.forEach((p,k)=>{g.fillStyle=p[1];g.fillText(p[0],xx,yy);xx+=wd[k]+g.measureText(sep).width});g.textAlign="center";
 h.sx=hx;h.sy=hy;h.slx=lx;h.sly=ly}

