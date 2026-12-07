"use strict";
/* ---------- ARVEX face: copied from v13 drawFace (only the clock is made controllable, for reduced motion) ---------- */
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

/* ---------- interaction: same as v13 (click a group to zoom, click a role for the panel, face for shared knowledge) ---------- */
let mouseSeen=false;
function pick(mx,my){let b=null,bd=1e9;nodes.forEach(n=>{if(!n.j)return;const d=Math.hypot(n.sx-mx,n.sy-my);if(d<Math.max(n.sr,14)&&d<bd){bd=d;b=n}});return b}
function hubAt(mx,my){return hubs.find(h=>Math.hypot(h.sx-mx,h.sy-my)<22||Math.hypot(h.slx-mx,h.sly-my)<50)}
cv.addEventListener("pointermove",e=>{if(e.pointerType==="mouse"){mouseSeen=true;mt.x=(e.clientX/W-.5)*2;mt.y=(e.clientY/H-.5)*2}
 const n=focus>=0?pick(e.clientX,e.clientY):null,h=hubAt(e.clientX,e.clientY),nh=n?{hub:n.hub}:(h?{hub:h}:null);
 if((nh&&nh.hub)!==(hover&&hover.hub)){hover=nh;kick()}cv.style.cursor=(nh||n||Math.hypot(e.clientX-faceXY[0],e.clientY-faceXY[1])<hubs.R*.7*zoom)?"pointer":"default"});
cv.addEventListener("pointerleave",()=>{mt.x=0;mt.y=0;if(hover){hover=null;kick()}});
cv.onclick=e=>{const mx=e.clientX,my=e.clientY,[bx,by]=faceXY;
 if(focus>=0){const n=pick(mx,my);if(n){openJob(n.j);return}}
 const h=hubAt(mx,my);if(h){setFocus(h.i);return}
 if(Math.hypot(mx-bx,my-by)<hubs.R*.7*zoom){openBrain();return}
 setFocus(-1);closeP()};
function setFocus(i,now){focus=i;let z1=1,c1={x:0,y:0};
 if(i>=0){const h=hubs[i];z1=2.3;c1={x:h.x*.85+hubs.cx*.15-W/2,y:h.y*.85+hubs.cy*.15-H/2}}
 tw={t0:performance.now(),d:(reduce||now)?0:950,z0:zoom,z1,c0:{x:cam.x,y:cam.y},c1};
 $("hudView").textContent=i<0?"ALL GROUPS":DEPTS[i].n+" · "+DEPTS[i].jobs.length+" ROLES";$("back").classList.toggle("on",i>=0);kick()}
addEventListener("keydown",e=>{const n=hubs.length;if(e.key==="ArrowRight")setFocus((focus+1)%n);if(e.key==="ArrowLeft")setFocus(focus<=0?n-1:focus-1);if(e.key==="Escape"){if(panelOpen)closeP();else setFocus(-1)}});
$("back").onclick=()=>{setFocus(-1);closeP()};

/* ---------- glass side panel ---------- */
const P=$("panel"),PC=$("pc");let panelOpen=false,lastFocus=null;
function openP(html){PC.innerHTML=html;lastFocus=document.activeElement;P.classList.remove("open");void P.offsetWidth;P.classList.add("open");P.setAttribute("aria-hidden","false");panelOpen=true;P.scrollTop=0;$("x").focus({preventScroll:true})}
function closeP(){if(!panelOpen)return;P.classList.remove("open");P.setAttribute("aria-hidden","true");panelOpen=false;lastFocus&&lastFocus.focus&&lastFocus.focus({preventScroll:true})}
$("x").onclick=closeP;
const sparkPath=(v,w,h)=>v.map((y,k)=>(k?"L":"M")+(k*w/(v.length-1)).toFixed(1)+","+(h-y*h/60).toFixed(1)).join(" ");
function jobHTML(j){const d=j.dept,sibs=d.jobs.filter(x=>x!==j).slice(0,3),di=DEPTS.indexOf(d);let s=j.k*31+di*7+3;const r=()=>(s=(s*16807)%2147483647)/2147483647;
 const act=Array.from({length:14},(_,k)=>j.st==="w"?20+k*2.4+r()*14:j.st==="q"?16+Math.sin(k)*8+r()*8:4+r()*8),sp=sparkPath(act,300,56);
 return '<div class="ptag" style="color:'+d.c+'">'+esc(d.n)+' · '+LADN[j.level]+'<span class="pill '+j.st+'">● '+ST[j.st]+'</span></div>'
 +'<h2>'+esc(j.name)+'</h2><div class="sub">'+esc(d.n.toLowerCase())+' · '+esc(d.sub)+'</div><span class="ex">EXAMPLE DATA</span>'
 +'<h4>NOW</h4><div class="now'+(j.st==="d"?" idle":"")+'">'+(j.task?esc(j.task):"Idle. No ticket assigned; ready when the coordinator hands one out.")+'</div>'
 +'<h4>ACTIVITY · LAST 14 DAYS</h4><svg viewBox="0 0 300 56" preserveAspectRatio="none" aria-hidden="true"><path d="'+sp+' L300,56 L0,56 Z" fill="rgba(94,232,201,.10)"/><path d="'+sp+'" fill="none" stroke="#5ee8c9" stroke-width="1.6" vector-effect="non-scaling-stroke"/></svg>'
 +'<div class="kp"><span><i>LOAD</i>'+esc(j.load.toUpperCase())+'</span><span><i>LAST ACTIVE</i>'+esc(j.last.toUpperCase())+'</span></div>'
 +'<h4>BUILDS ON</h4>'+sibs.map(x=>'<span class="chip">'+esc(x.name)+'</span>').join("")
 +'<h4>THE LADDER</h4><table>'+["led","assisted","auto"].map(l=>'<tr class="'+(l===j.level?"on":"")+'"><td>'+LADN[l]+'</td><td>'+LAD[l]+'</td></tr>').join("")+'</table>'
 +'<h4>THE HUMAN</h4><div class="box">Dilshan approves looks and presses Submit/Publish; he types passwords and codes.</div>'
 +'<h4>YOUR STATUS</h4><div class="sb">'+["Not started","In development","Live"].map(x=>'<button class="'+(j.status===x?"on":"")+'" data-s="'+x+'" aria-pressed="'+(j.status===x)+'">'+x.toUpperCase()+'</button>').join("")+'</div>'}
function openJob(j){openP(jobHTML(j));bind(j)}
function bind(j){PC.querySelectorAll(".sb button").forEach(b=>b.onclick=()=>{j.status=b.dataset.s;PC.innerHTML=jobHTML(j);bind(j);kick()})}
function openBrain(){openP('<div class="ptag">CENTRE · CORE</div><h2>ARVEX</h2><div class="sub">Shared knowledge every group pulls from</div><span class="ex">EXAMPLE DATA</span><h4>OFFICE NOW</h4><div class="kp"><span><i>WORKING</i>'+ALL.w+'</span><span><i>WAITING</i>'+ALL.q+'</span><span><i>IDLE</i>'+ALL.d+'</span></div><h4>SHARED KNOWLEDGE</h4>'+BRAIN.map(b=>'<div class="box">'+esc(b)+'</div>').join(""))}

/* HUD clock */
function clock(){const d=new Date();$("hudClock").textContent="LOCAL "+String(d.getHours()).padStart(2,"0")+":"+String(d.getMinutes()).padStart(2,"0")+(reduce?" · REDUCED MOTION":" · LIVE FX")}
clock();setInterval(clock,30000);
addEventListener("resize",size);
size();
