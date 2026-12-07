"use strict";
/* Option A: each job is a particle orbiting its role orb. Collapsed (tight, small) in the overview; expands outward, staggered, when its group is opened. */
function drawSwarm(n,h,x,y,r,dim,big){const w=n.j.work,m=w.length;if(!m)return;
 g.globalCompositeOperation="lighter";
 w.forEach((it,k)=>{const p=exP(h,k,m),[s,ks,cap]=shellOf(k),wk=it.st==="w";
  const rad=r+(4+s*3)*(1-p)+(12+s*9)*p,sp=(wk?1.25:.22)*(s%2?-1:1)*(nearRole===n.j?.1:1);it.ang=(it.ang||0)+DT*sp;const a=it.ph*.6+ks/cap*6.283+it.ang;
  const px=x+Math.cos(a)*rad,py=y+Math.sin(a)*rad*(.8+.2*p),pr=(wk?2.1:1.25)*(1+p*.7),al=(wk?.95:.5)*dim*(hiTip===it?1.4:1);
  const gl=g.createRadialGradient(px,py,0,px,py,pr*(wk?5:3.5));gl.addColorStop(0,wk?"rgba(220,250,255,"+.55*al+")":"rgba(255,201,107,"+.4*al+")");gl.addColorStop(1,"rgba(0,0,0,0)");
  g.fillStyle=gl;g.beginPath();g.arc(px,py,pr*(wk?5:3.5),0,6.283);g.fill();
  g.fillStyle=wk?"rgba(255,255,255,"+al+")":"rgba(255,215,150,"+al+")";g.beginPath();g.arc(px,py,pr,0,6.283);g.fill();
  if(hiTip===it){g.strokeStyle="rgba(255,225,160,.95)";g.lineWidth=1.2;g.beginPath();g.arc(px,py,pr+4,0,6.283);g.stroke()}
  it.sx=px;it.sy=py;PICK.push({it,x:px,y:py,r:Math.max(7,pr+4)})});
 g.globalCompositeOperation="source-over"}

/* Option B: each job is a leaf on the role's branch, fanned out on rings, labelled with its ticket number. */
function drawLeaves(n,h,x,y,r,dim,big){const L=n.leaves,m=L.length;if(!m)return;
 L.forEach(lf=>{const it=lf.it,p=exP(h,lf.idx,m),q=.3+.7*p,wx=n.x+(lf.x-n.x)*q,wy=n.y+(lf.y-n.y)*q,[lx,ly]=T(wx,wy),wk=it.st==="w",a=(.35+.65*p)*dim;
  g.globalCompositeOperation="lighter";g.strokeStyle=wk?"rgba(200,245,255,"+.55*a+")":"rgba(255,215,150,"+.35*a+")";g.lineWidth=wk?1.2:.8;
  g.beginPath();g.moveTo(x,y);g.lineTo(lx,ly);g.stroke();
  if(wk&&!reduce){const f=(FT*.8+it.ph)%1;g.fillStyle="rgba(255,255,255,"+.9*a+")";g.beginPath();g.arc(x+(lx-x)*f,y+(ly-y)*f,1.4,0,6.283);g.fill()}
  g.globalCompositeOperation="source-over";
  const lr=(big?4.2:1.6)*(.6+.4*p)*(zoom>3?1.3:1);orb(lx,ly,lr,it.st,a,it.ph,false);
  if(hiTip===it){g.strokeStyle="rgba(255,225,160,.95)";g.lineWidth=1.2;g.beginPath();g.arc(lx,ly,lr+4,0,6.283);g.stroke()}
  if(zoom>1.6&&p>.5){g.textAlign="center";g.font=(zoom>3?"600 10px":"9px")+" Consolas,monospace";g.fillStyle=wk?"rgba(233,253,255,"+a*(p-.5)*2+")":"rgba(255,215,150,"+.85*a*(p-.5)*2+")";g.fillText("#"+it.r.ref,lx,ly+lr+10)}
  it.sx=lx;it.sy=ly;if(p>.2)PICK.push({it,x:lx,y:ly,r:Math.max(8,lr+5)})})}

/* ---------- ARVEX face: copied from v13 drawFace ---------- */
let faceXY=[0,0];
const BLUE="74,168,255",ORG="255,155,61",MIST=[];for(let i=0;i<110;i++)MIST.push({x:(Math.random()-.5)*.5,p:Math.random(),s:.05+Math.random()*.08});
function drawFace(cx,cy,R){
 const hw=.36*R,top=cy-.62*R,hh=.9*R,hc=top+hh*.5,t2=FT;
 const half=v=>hw*Math.sqrt(Math.max(0,1-v*v))*(v>0?1-.22*v:1);
 g.save();g.lineCap="round";
 g.setLineDash([3,5]);g.lineWidth=1;for(let i=0;i<7;i++){g.strokeStyle="rgba("+BLUE+","+(.2-i*.02)+")";g.beginPath();g.arc(cx,hc+.1*R,R*(.52+i*.1)+Math.sin(t2*.8+i)*2,0,6.283);g.stroke()}g.setLineDash([]);
 MIST.forEach(m=>{if(!reduce)m.p=(m.p+m.s*.016)%1;const y=top-m.p*.55*R,x=cx+m.x*R*(1-m.p*.4)+Math.sin(t2+m.x*9)*2;g.fillStyle="rgba(150,210,255,"+(1-m.p)*.8+")";g.fillRect(x,y,1.6,1.6)});
 g.save();g.beginPath();for(let i=0;i<=60;i++){const v=-1+2*i/60,y=hc+v*hh/2;g.lineTo(cx+half(v),y)}for(let i=60;i>=0;i--){const v=-1+2*i/60,y=hc+v*hh/2;g.lineTo(cx-half(v),y)}g.closePath();g.clip();
 for(let i=0;i<30;i++){const v=-.95+i*.062,y=hc+v*hh/2,w=half(v),face=v>-.18&&v<.55;g.beginPath();
  for(let k=0;k<=24;k++){const u=-1+2*k/24,x=cx+u*w;let off=Math.sin(u*5+t2*1.4+v*9)*(face?1.8:.9)*R/90;if(face)off-=Math.exp(-(u*u)/.03)*Math.exp(-((v-.12)*(v-.12))/.02)*R*.09;k?g.lineTo(x,y+off):g.moveTo(x,y+off)}
  g.strokeStyle=face?"rgba("+ORG+","+(.75-Math.abs(v-.2)*.5)+")":"rgba("+BLUE+",.5)";g.lineWidth=1;g.stroke()}
 g.restore();
 g.shadowColor="rgba("+BLUE+",1)";g.shadowBlur=12;g.strokeStyle="rgba(110,190,255,.95)";g.lineWidth=2.2;g.beginPath();
 for(let i=0;i<=60;i++){const v=-1+2*i/60;const x=cx+half(v),y=hc+v*hh/2;i?g.lineTo(x,y):g.moveTo(x,y)}g.stroke();g.beginPath();
 for(let i=0;i<=60;i++){const v=-1+2*i/60;const x=cx-half(v),y=hc+v*hh/2;i?g.lineTo(x,y):g.moveTo(x,y)}g.stroke();g.shadowBlur=0;
 const ch=hc+hh/2,sh=cy+.8*R;g.strokeStyle="rgba("+BLUE+",.8)";g.lineWidth=1.8;
 [-1,1].forEach(sd=>{g.beginPath();g.moveTo(cx+sd*.17*R,ch-.03*R);g.quadraticCurveTo(cx+sd*.17*R,ch+.18*R,cx+sd*.5*R,ch+.24*R);g.quadraticCurveTo(cx+sd*.8*R,ch+.3*R,cx+sd*.9*R,sh);g.stroke()});
 for(let i=1;i<7;i++){g.strokeStyle="rgba("+BLUE+","+(.28-i*.03)+")";g.beginPath();g.moveTo(cx-.3*R-i*.08*R,ch+.3*R+i*.07*R);g.quadraticCurveTo(cx,ch+.18*R+i*.1*R,cx+.3*R+i*.08*R,ch+.3*R+i*.07*R);g.stroke()}
 const oy=ch+.34*R;g.strokeStyle="rgba(255,190,90,.9)";g.lineWidth=1.3;g.beginPath();g.moveTo(cx,ch+.02*R);
 for(let i=1;i<=6;i++)g.lineTo(cx+(i%2?1:-1)*(3+Math.sin(t2*5+i)*3)*R/90,ch+.02*R+i*(oy-ch-.02*R)/6);g.stroke();
 for(let i=0;i<70;i++){const a=i*2.4,r=Math.sqrt(i/70)*.07*R;g.fillStyle="rgba(255,225,170,"+(.5+.4*Math.sin(t2*3+i))+")";g.fillRect(cx+Math.cos(a+t2*.4)*r,oy+Math.sin(a+t2*.4)*r,1.6,1.6)}
 g.textAlign="center";g.fillStyle="rgba("+BLUE+",.9)";g.font="600 "+Math.max(8,R*.075)+"px monospace";g.fillText("A R V E X  ·  S T A N D I N G  B Y",cx,cy+R*.98);
 g.restore()}

/* ---------- interaction ---------- */
let mouseSeen=false,hiTip=null,tipFor=null,tipXY=[0,0];
function pick(mx,my){let b=null,bd=1e9;nodes.forEach(n=>{if(!n.j||n.sx===undefined)return;const d=Math.hypot(n.sx-mx,n.sy-my);if(d<Math.max(n.sr,14)&&d<bd){bd=d;b=n}});return b}
function pickWorker(mx,my){let b=null,bd=1e9;PICK.forEach(p=>{const d=Math.hypot(p.x-mx,p.y-my);if(d<p.r&&d<bd){bd=d;b=p}});return b}
function hubAt(mx,my){return hubs.find(h=>Math.hypot(h.sx-mx,h.sy-my)<22||Math.hypot(h.slx-mx,h.sly-my)<50)}
const TIP=$("tip");
function tip(it,xy){tipFor=it;hiTip=it;if(!it){TIP.classList.remove("on");return}
 TIP.innerHTML='<i>'+(it.st==="w"?"● WORKING":"● WAITING")+' · '+esc(it.r.role.toUpperCase())+'</i>#'+it.r.ref+' · '+esc(it.r.title);TIP.classList.add("on");placeTip()}
function placeTip(){if(!tipFor)return;const x=tipFor.sx,y=tipFor.sy,w=TIP.offsetWidth,h=TIP.offsetHeight;
 TIP.style.left=Math.max(8,Math.min(W-w-8,x+14))+"px";TIP.style.top=Math.max(8,Math.min(H-h-8,y-h-12))+"px"}
cv.addEventListener("pointermove",e=>{if(e.pointerType==="mouse"){mouseSeen=true;mt.x=(e.clientX/W-.5)*2;mt.y=(e.clientY/H-.5)*2}
 const wk=e.pointerType==="mouse"&&MODE!=="C"?pickWorker(e.clientX,e.clientY):null;if((wk&&wk.it)!==tipFor){tip(wk?wk.it:null);kick()}
 {let b=null,bd=90;nodes.forEach(m=>{if(m.j&&m.sx!==undefined){const d=Math.hypot(m.sx-e.clientX,m.sy-e.clientY);if(d<bd){bd=d;b=m.j}}});nearRole=b}
 const n=focus>=0?pick(e.clientX,e.clientY):null,h=hubAt(e.clientX,e.clientY),nh=n?{hub:n.hub}:(h?{hub:h}:null);
 if((nh&&nh.hub)!==(hover&&hover.hub)){hover=nh;kick()}cv.style.cursor=(wk||nh||n||Math.hypot(e.clientX-faceXY[0],e.clientY-faceXY[1])<hubs.R*.7*zoom)?"pointer":"default"});
cv.addEventListener("pointerleave",()=>{mt.x=0;mt.y=0;nearRole=null;tip(null);if(hover){hover=null;kick()}});
cv.onclick=e=>{const mx=e.clientX,my=e.clientY,[bx,by]=faceXY;
 const wk=MODE!=="C"?pickWorker(mx,my):null;
 if(wk){const it=wk.it,di=DEPTS.indexOf(it.dept);if(focus!==di){roleZoom=null;setFocus(di)}openWork(it,()=>[it.sx,it.sy]);return}
 if(focus>=0){const n=pick(mx,my);if(n){if(MODE==="B"&&n.j.work.length)zoomRole(n);openRole(n.j,()=>[n.sx,n.sy]);return}}
 const h=hubAt(mx,my);if(h){closeP();roleZoom=null;setFocus(h.i);if(MODE==="C")openDrawer(h.i);return}
 if(Math.hypot(mx-bx,my-by)<hubs.R*.7*zoom){openBrain(()=>faceXY.slice());return}
 goBack(true)};
function setFocus(i,now){const changed=focus!==i;focus=i;let z1=1,c1={x:0,y:0};
 if(i>=0){const h=hubs[i];let pts;
  if(roleZoom){const n=NODE.get(roleZoom);if(n&&n.hub===h)pts=[n,...n.leaves];else roleZoom=null}
  if(!pts){pts=[h];h.mine.forEach(n=>{if(n.j){pts.push(n);if(MODE==="B")pts.push(...n.leaves)}})}
  const f=fit(pts,roleZoom?4.2:2.3);z1=f.z;c1=f.c}
 tw={t0:performance.now(),d:(reduce||now)?0:950,z0:zoom,z1,c0:{x:cam.x,y:cam.y},c1};
 hubs.forEach(h=>{const want=h.i===i?1:0;if(h.exW!==want){h.exW=want;h.exT0=performance.now()+(want?260:0)}if(reduce||now)h.exT0=-1e9});
 $("hudView").textContent=i<0?"ALL GROUPS":DEPTS[i].n+(roleZoom?" · "+roleZoom.name.toUpperCase():" · "+DEPTS[i].jobs.length+" ROLES");$("back").classList.toggle("on",i>=0);
 $("back").textContent=roleZoom?"‹ "+DEPTS[i].n:"‹ ALL GROUPS";kick()}
/* zoom and centre that fit a set of world points between the top bars and the hint line */
function fit(pts,zmax){let x0=1e9,y0=1e9,x1=-1e9,y1=-1e9;pts.forEach(p=>{x0=Math.min(x0,p.x);x1=Math.max(x1,p.x);y0=Math.min(y0,p.y);y1=Math.max(y1,p.y)});
 // keep clear of the open glass panel (left) and drawer (right, or a bottom sheet on phones)
 const rl=panelOpen&&W>=700?Math.min(440,W):0,rr=MODE==="C"&&drawerOpen&&W>600?Math.min(440,W):0,rb=MODE==="C"&&drawerOpen&&W<=600?H*.58:0;
 const top=W<600?150:120,bot=rb?rb+10:(W<600?90:80),aw=Math.max(160,W-rl-rr-(W<600?50:120)),ah=Math.max(90,H-top-bot-(rb?0:50));
 const z=Math.max(rb?.8:1,Math.min(zmax,aw/Math.max(1,x1-x0),ah/Math.max(1,y1-y0)));
 const cx=(x0+x1)/2,cy=(y0+y1)/2,sx=rl+(W-rl-rr)/2,sy=top+ah/2+(rb?0:25);return{z,c:{x:cx-W/2+(W/2-sx)/z,y:cy-H/2+(H/2-sy)/z}}}
function zoomRole(n){roleZoom=n.j;setFocus(DEPTS.indexOf(n.j.dept))}
function refocus(){if(focus>=0)setFocus(focus)}
/* One step back, reversing the last step: panel -> drawer -> role zoom -> group */
function goBack(all){if(panelOpen){closeP();if(!all)return}
 if(drawerOpen){closeDrawer();if(!all)return}
 if(roleZoom){roleZoom=null;setFocus(focus);if(!all)return}
 hiRole=null;setFocus(-1)}
addEventListener("keydown",e=>{const n=hubs.length;if(e.target&&e.target.closest&&e.target.closest("#panel,#drawer")&&e.key.startsWith("Arrow"))return;
 if(e.key==="ArrowRight"||e.key==="ArrowLeft"){closeP();roleZoom=null;const i=e.key==="ArrowRight"?(focus+1)%n:(focus<=0?n-1:focus-1);setFocus(i);if(MODE==="C")openDrawer(i)}
 if(e.key==="Escape")goBack(false)});
$("back").onclick=()=>goBack(false);

/* ---------- glass side panel: grows out of the clicked node, shrinks back into it ---------- */
const P=$("panel"),PC=$("pc");let panelOpen=false,lastFocus=null,orgFn=null;
function setOrigin(){if(!orgFn)return;const o=orgFn()||[0,H/2];P.style.setProperty("--ox",Math.round(o[0])+"px");P.style.setProperty("--oy",Math.round(o[1])+"px")}
function openP(html,org){PC.innerHTML=html;let k=0;PC.querySelectorAll(".rv").forEach(el=>el.style.setProperty("--d",Math.min(k++,14)));
 if(org)orgFn=org;
 if(!panelOpen){setOrigin();lastFocus=document.activeElement;P.classList.add("open");P.setAttribute("aria-hidden","false");panelOpen=true;refocus()}
 P.scrollTop=0;$("x").focus({preventScroll:true})}
function closeP(instant){if(!panelOpen)return;setOrigin();
 if(instant){P.style.transition="none";P.classList.remove("open");void P.offsetWidth;P.style.transition=""}else P.classList.remove("open");
 P.setAttribute("aria-hidden","true");panelOpen=false;hiRole=drawerOpen?hiRole:null;refocus();
 if(lastFocus&&lastFocus.focus&&document.contains(lastFocus))lastFocus.focus({preventScroll:true})}
$("x").onclick=()=>closeP();
function rowHTML(it,cls,extra){return '<button class="'+cls+'" data-i="'+it.i+'"'+(extra||"")+'><i class="lt '+it.st+'"></i><b>#'+it.r.ref+'</b><span>'+esc(it.r.title)+'</span>'
 +(cls==="row"?'<em class="rl">'+esc(it.role.name)+' · '+esc(it.r.role)+'</em>':'')+'<em>'+esc(it.r.workflow)+' · RUN '+it.r.run+' · '+it.model.toUpperCase()+' (EST.)</em></button>'}
function workHTML(it){const d=it.dept,others=it.role.work.filter(x=>x!==it);
 return '<div class="ptag rv" style="color:'+d.c+'">'+esc(d.n)+' · '+esc(it.r.role.toUpperCase())+'<span class="pill '+it.st+'">● '+ST[it.st]+'</span></div>'
 +'<h2 class="rv">'+esc(it.role.name)+'</h2><div class="sub rv">snapshot role "'+esc(it.r.role)+'" · stage '+esc(it.r.group)+(it.fb?' · no matching role, placed in OPERATIONS':'')+'</div><span class="ex rv">SNAPSHOT DATA</span>'
 +'<h4 class="rv">CURRENT JOB</h4><div class="now rv">'+esc(it.r.title)+'</div>'
 +'<table class="rv"><tr><td>TICKET</td><td><a href="#">#'+it.r.ref+'</a></td></tr><tr><td>WORKFLOW</td><td>'+esc(it.r.workflow)+'</td></tr><tr><td>RUN</td><td>#'+it.r.run+'</td></tr>'
 +'<tr><td>MODEL</td><td>'+it.model+'<span class="est">ESTIMATE</span></td></tr><tr><td>TIME</td><td>—</td></tr><tr><td>RAW STATUS</td><td>'+esc(it.r.status)+(it.known?"":" (unknown, counted as waiting)")+'</td></tr></table>'
 +(others.length?'<h4 class="rv">SAME ROLE · '+others.length+' MORE</h4>'+others.map(x=>rowHTML(x,"jr rv")).join(""):"")}
function roleHTML(j){const d=j.dept,w=j.work.filter(x=>x.st==="w").length,q=j.work.length-w;
 return '<div class="ptag rv" style="color:'+d.c+'">'+esc(d.n)+'<span class="pill '+j.st+'">● '+ST[j.st]+'</span></div><h2 class="rv">'+esc(j.name)+'</h2><div class="sub rv">'+esc(d.n.toLowerCase())+' · '+esc(d.sub)+'</div><span class="ex rv">SNAPSHOT DATA</span>'
 +'<div class="kp rv"><span><i>WORKING</i>'+w+'</span><span><i>WAITING</i>'+q+'</span><span><i>MODEL</i>'+(j.work[0]?j.work[0].model.toUpperCase():"—")+'</span></div>'
 +(j.work.length?'<h4 class="rv">JOBS · WORKING FIRST</h4>'+j.work.map(x=>rowHTML(x,"jr rv")).join(""):'<h4 class="rv">NOW</h4><div class="now idle rv">Idle. No job for this role in the snapshot.</div>')}
function nodeOrigin(j){const n=NODE.get(j);return()=>n?[n.sx,n.sy]:[0,H/2]}
function openWork(it,org){hiRole=it.role;openP(workHTML(it),org||(()=>it.sx&&MODE!=="C"&&focus===DEPTS.indexOf(it.dept)?[it.sx,it.sy]:nodeOrigin(it.role)()));kick()}
function openRole(j,org){hiRole=j;openP(roleHTML(j),org);kick()}
function openBrain(org){const rows=DEPTS.map(d=>'<tr><td>'+esc(d.n)+'</td><td>'+d.cnt.w+' working · '+d.cnt.q+' waiting · '+d.idle+' idle roles</td></tr>').join("");
 openP('<div class="ptag rv">CENTRE · CORE</div><h2 class="rv">ARVEX</h2><div class="sub rv">Snapshot '+esc(SNAP.generated||SNAP.generated_at)+'</div><span class="ex rv">SNAPSHOT DATA</span>'
 +'<h4 class="rv">OFFICE NOW</h4><div class="kp rv"><span><i>WORKING</i>'+ALL.w+'</span><span><i>WAITING</i>'+ALL.q+'</span><span><i>ROWS PLACED</i>'+PLACED+'/'+SNAP.rows.length+'</span></div>'
 +'<h4 class="rv">BY GROUP</h4><table class="rv">'+rows+'</table>'
 +'<h4 class="rv">HOW JOBS ARE PLACED</h4><div class="box rv">Working = in_progress. Waiting = queued, requested, pending. Developer, Developer (fix round), Builder go to ENGINEERING; Reviewer, Code reviewer, Security reviewer, QA tester, Re-checker, Approver go to QUALITY; other roles by name, else OPERATIONS. Model is the office default (developers Sonnet, reviewers and approver Opus), an ESTIMATE. Time is not in the data, shown as —.</div>'
 +'<h4 class="rv">SHARED KNOWLEDGE</h4>'+BRAIN.map(b=>'<div class="box rv">'+esc(b)+'</div>').join(""),org)}
PC.addEventListener("click",e=>{const b=e.target.closest(".jr");if(b){openWork(WK[+b.dataset.i]);PC.querySelectorAll(".rv").forEach(el=>{el.style.animation="none";void el.offsetWidth;el.style.animation=""})}});
PC.addEventListener("pointerover",e=>{const b=e.target.closest(".jr");if(b){hiRole=WK[+b.dataset.i].role;kick()}});

/* ---------- Option C drawer ---------- */
const D=$("drawer"),DC=$("dc");let drawerOpen=false,drawerGroup=-1;
function openDrawer(i){const d=DEPTS[i],list=d.jobs.flatMap(j=>j.work).sort((a,b)=>STORD(a.st)-STORD(b.st)||a.r.ref-b.r.ref||a.i-b.i),idle=d.jobs.filter(j=>!j.work.length);drawerGroup=i;
 DC.innerHTML='<div class="dt dr" style="color:'+d.c+';--i:0">'+esc(d.n)+' · DEEP DIVE</div><h3 class="dr" style="--i:1">'+esc(d.n)+'</h3><div class="ds dr" style="--i:2">'+list.length+' workers · <span class="dw">'+d.cnt.w+' working</span> · <span class="dq">'+d.cnt.q+' waiting</span> · '+d.idle+' idle roles</div><span class="ex dr" style="--i:2">SNAPSHOT DATA</span>'
 +(list.length?'<h4 class="dr" style="--i:3">EVERY WORKER · WORKING FIRST</h4>'+list.map((it,k)=>rowHTML(it,"row",' style="--i:'+Math.min(k+3,24)+'"')).join(""):'<h4 class="dr" style="--i:3">NO JOBS IN THE SNAPSHOT</h4>')
 +(idle.length?'<h4 class="dr" style="--i:4">IDLE ROLES</h4><div class="dr" style="--i:5">'+idle.map(j=>'<span class="idle">'+esc(j.name)+'</span>').join("")+'</div>':"");
 if(!drawerOpen){D.classList.add("open");D.setAttribute("aria-hidden","false");drawerOpen=true}
 else{DC.querySelectorAll(".row,.dr").forEach(el=>{el.style.animation="none";void el.offsetWidth;el.style.animation=""})}
 D.scrollTop=0;refocus()}
function closeDrawer(){if(!drawerOpen)return;D.classList.remove("open");D.setAttribute("aria-hidden","true");drawerOpen=false;hiRole=null;refocus()}
$("dx").onclick=()=>closeDrawer();
DC.addEventListener("click",e=>{const b=e.target.closest(".row");if(b){const it=WK[+b.dataset.i];openWork(it,nodeOrigin(it.role))}});
const hiOn=e=>{const b=e.target.closest(".row");if(b){DC.querySelectorAll(".row.hi").forEach(x=>x.classList.remove("hi"));b.classList.add("hi");hiRole=WK[+b.dataset.i].role;kick()}};
DC.addEventListener("pointerover",hiOn);DC.addEventListener("focusin",hiOn);
DC.addEventListener("pointerleave",()=>{if(!panelOpen){hiRole=null;kick()}});

function clock(){const d=new Date();$("hudClock").textContent="LOCAL "+String(d.getHours()).padStart(2,"0")+":"+String(d.getMinutes()).padStart(2,"0")+(reduce?" · REDUCED MOTION":" · LIVE FX")}
clock();setInterval(clock,30000);
addEventListener("resize",size);
size();setMode(MODE);
