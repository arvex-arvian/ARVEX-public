// EDIT THIS: departments and jobs (placeholders from the ARVEX office rules; rename freely)
const DEPTS=[
 {n:"EARNING",sub:"offers · sales · income",c:"#f4d35e",jobs:["Opportunity scouting","Earnings forecast","Offer pages","Fiverr gigs","Gumroad products","Outreach","Pricing tests","Income tracking"]},
 {n:"CONTENT",sub:"scripts · video · shorts",c:"#ff7a8a",jobs:["Idea bank","Scriptwriting","Veo video batches","Captions","Thumbnails","Look previews","Short repurposing","Quality check"]},
 {n:"PUBLISHING",sub:"runsheets · upload · verify",c:"#b79cff",jobs:["Runsheet builder","YouTube upload","Instagram post","TikTok post","Pinned comment verify","Schedule calendar","Post-live VERIFY"]},
 {n:"ENGINEERING",sub:"ARVEX code · tests · PRs",c:"#5eead4",jobs:["Wake word / hotkey","Speech-to-text","Claude context","Edge TTS voice","Particle face UI","Code review","Test runner","PR merge"]},
 {n:"RESEARCH",sub:"markets · tools · ideas",c:"#7cc4ff",jobs:["Market mapping","Competitor watch","Tool scouting","Trend signals","Measured vs estimate","Source log"]},
 {n:"OPERATIONS",sub:"tickets · threads · laptops",c:"#9be28b",jobs:["Gitea tickets","Thread coordinator","Status from memory","Laptop file moves","Push notifications","To-do list","Discuss-later list","Rule broadcast"]},
 {n:"BACK OFFICE",sub:"accounts · money · admin",c:"#ffb86b",jobs:["Account signups","Income ledger","Usage tracking","Copy boxes","Passwords handoff","Tax notes"]}
];
const LAD={led:"A person does it; Claude gives drafts and checks.",assisted:"Claude does the work and fills the forms; Dilshan reviews and presses Submit.",auto:"Runs by itself from a runsheet, with a VERIFY step at the end."};
const BRAIN=["Standing rules (earning first, tickets always, fill all, he only submits)","Project memory: status, ids, lists","Current laptop and Melbourne time (AEDT)","Brand: ARVEX, British male voice, holographic particle face","Earnings forecasts: worst / likely / best, marked ESTIMATE","Runsheets and VERIFY steps"];
// the 37 staff roles from the ARVEX repo (.claude/agents), grouped into 5 departments
const RG=[["ENGINEERING","code · voice · AI · bugs","#5eead4",["backend-developer","frontend-developer","ios-developer","ai-engineer","ml-engineer","voice-engineer","automation-engineer","integrations-engineer","bug-fix-engineer"]],
 ["QUALITY","tests · review · approval","#9be28b",["qa-tester","mobile-qa-tester","code-reviewer","approver","security-reviewer","accessibility-specialist","performance-engineer"]],
 ["OPERATIONS","release · reliability · delivery","#7cc4ff",["devops-engineer","reliability-engineer","release-manager","delivery-lead","chief-operating-officer","engineering-manager"]],
 ["PRODUCT & DESIGN","plans · design · docs","#b79cff",["product-manager","solution-architect","tech-lead","ui-designer","prototyper","conversation-designer","technical-writer"]],
 ["GROWTH","marketing · sales · money","#f4d35e",["head-of-growth","marketing-manager","content-creator","copywriter","seo-listing-specialist","sales-proposal-writer","finance-pricing-analyst","customer-success"]]];
DEPTS.length=0;RG.forEach(r=>DEPTS.push({n:r[0],sub:r[1],c:r[2],jobs:r[3].map(x=>x.replace(/-/g," "))}));
let seed=7;const rnd=()=>(seed=(seed*16807)%2147483647)/2147483647;
DEPTS.forEach((d,i)=>{d.jobs=d.jobs.map((j,k)=>({name:j,dept:d,level:["led","assisted","auto"][(i+k)%3],status:"Not started"}))});
try{const s=JSON.parse(localStorage.getItem("officemap")||"{}");DEPTS.forEach(d=>d.jobs.forEach(j=>{if(s[d.n+j.name])j.status=s[d.n+j.name]}))}catch(e){}
const cv=document.getElementById("cv"),g=cv.getContext("2d");let W,H,dpr;
let nodes=[],hubs=[],parts=[],focus=-1,zoom=1,tz=1,cam={x:0,y:0},tcam={x:0,y:0},hover=null;
function size(){dpr=devicePixelRatio||1;W=innerWidth;H=innerHeight;cv.width=W*dpr;cv.height=H*dpr;g.setTransform(dpr,0,0,dpr,0,0);build()}
function build(){
 seed=7;nodes=[];hubs=[];const R=Math.min(W,H)*(W<600?.17:.135),cx=W/2,cy=H/2+10,N=DEPTS.length;
 hubs.cx=cx;hubs.cy=cy;hubs.R=R;
 DEPTS.forEach((d,i)=>{const a=-Math.PI/2+i*2*Math.PI/N,hx=cx+Math.cos(a)*R*1.45,hy=cy+Math.sin(a)*R*1.45;
  const hub={d,i,x:hx,y:hy,lx:Math.max(52,Math.min(W-52,cx+Math.cos(a)*R*(W<600?2.45:2.9))),ly:cy+Math.sin(a)*R*2.55};hubs.push(hub);
  const m=d.jobs.length;d.jobs.forEach((j,k)=>{const sp=1.9,aa=a-sp/2+sp*(k+.5)/m,len=R*(.6+rnd()*.8);
   const n={j,hub,x:hx+Math.cos(aa)*len,y:hy+Math.sin(aa)*len*.95,ph:rnd()};nodes.push(n);
   if(rnd()<.6){nodes.push({j:null,hub,par:n,x:n.x+Math.cos(aa+rnd()-.5)*R*.35,y:n.y+Math.sin(aa+rnd()-.5)*R*.35,ph:rnd()})}})});
 parts=[];const P=(x,y,k)=>parts.push({x:x*R*.5,y:y*R*.62,k:k||"f",ph:rnd()*6.28,h:170+rnd()*60});
 for(let i=0;i<110;i++){const a=i/110*6.283;P(Math.cos(a)*.78,Math.sin(a)*1.0*(Math.sin(a)>0?1:1.02))}
 [-1,1].forEach(sd=>{for(let i=0;i<26;i++){const a=i/26*6.283;P(sd*.36+Math.cos(a)*.16,-.2+Math.sin(a)*.07,"e")}
  for(let i=0;i<10;i++)P(sd*.36+(i/9-.5)*.36,-.38-Math.abs(i/9-.5)*.06*(sd))});
 for(let i=0;i<14;i++)P(0,-.15+i*.045);for(let i=0;i<10;i++){const a=i/9*Math.PI;P(Math.cos(a)*.14,.46+Math.sin(a)*.04)}
 for(let i=0;i<36;i++)P((i/35-.5)*.5,.62,"m");
 for(let i=0;i<150;i++){const a=rnd()*6.283,r=Math.sqrt(rnd());P(Math.cos(a)*.7*r,Math.sin(a)*.95*r,"d")}}
function col(c,a){return c+Math.round(Math.max(0,Math.min(1,a))*255).toString(16).padStart(2,"0")}
function T(x,y){return[(x-W/2-cam.x)*zoom+W/2,(y-H/2-cam.y)*zoom+H/2]}
let t=0;
function draw(){t+=.016;zoom+=(tz-zoom)*.08;cam.x+=(tcam.x-cam.x)*.08;cam.y+=(tcam.y-cam.y)*.08;
 g.clearRect(0,0,W,H);
 for(let i=0;i<60;i++){g.fillStyle="rgba(255,255,255,.35)";g.fillRect((i*977)%W,(i*613)%H,1.2,1.2)}
 const[bx,by]=T(hubs.cx,hubs.cy);
 drawFace(bx,by,hubs.R*zoom*(W<600?1:1.15));
 hubs.forEach(h=>{const dim=focus>=0&&focus!==h.i?.25:1,hot=(hover&&hover.hub===h)||focus===h.i,c=h.d.c,big=focus===h.i;
  const[hx,hy]=T(h.x,h.y);
  nodes.filter(n=>n.hub===h).forEach(n=>{const p=n.par?T(n.par.x,n.par.y):[hx,hy],[x,y]=T(n.x,n.y);
   g.strokeStyle=col("#ffffff",(hot?.55:.22)*dim);g.lineWidth=big&&n.j?2:1;g.beginPath();g.moveTo(p[0],p[1]);g.lineTo(x,y);g.stroke();
   const f=(t*.25+n.ph)%1;g.fillStyle=col(c,.9*dim);g.beginPath();g.arc(p[0]+(x-p[0])*f,p[1]+(y-p[1])*f,1.6,0,6.28);g.fill();
   const r=n.j?(big?15:3.6):2.2;
   g.fillStyle=col("#ffffff",(hot?1:.8)*dim);g.beginPath();g.arc(x,y,r,0,6.28);g.fill();
   if(n.j&&big){g.textAlign="center";g.fillStyle="#2a2a5c";g.font="700 11px sans-serif";g.fillText(n.j.name[0],x,y+4);
    g.fillStyle="#e9e6ff";g.font="600 11px sans-serif";g.fillText(n.j.name,x,y+r+14);
    if(n.j.status!=="Not started"){g.fillStyle=n.j.status==="Live"?"#9be28b":"#f9a88a";g.beginPath();g.arc(x+r+3,y-r+3,3.5,0,6.28);g.fill()}}
   n.sx=x;n.sy=y;n.sr=Math.max(r,9)});
  g.strokeStyle=col(c,.9*dim);g.lineWidth=1.5;g.fillStyle=col(c,.12*dim);g.beginPath();g.arc(hx,hy,14*Math.min(zoom,1.4),0,6.28);g.fill();g.stroke();
  g.fillStyle=col(c,dim);g.beginPath();g.arc(hx,hy,4,0,6.28);g.fill();
  const[lx,ly]=T(h.lx,h.ly);g.textAlign="center";g.fillStyle=hot?c:col("#e9e6ff",.85*dim);
  g.font=(hot?"600 ":"500 ")+Math.max(13,Math.min(W,H)*.022)*Math.min(zoom,1.3)+"px Cinzel,Georgia,serif";
  g.fillText(h.d.n.split("").join(" "),lx,ly);g.fillStyle=col("#8d8bb8",dim);g.font="10px sans-serif";if(W>=600)g.fillText(h.d.sub,lx,ly+16);
  h.sx=hx;h.sy=hy;h.slx=lx;h.sly=ly});
 requestAnimationFrame(draw)}

const BLUE="74,168,255",ORG="255,155,61",MIST=[];for(let i=0;i<110;i++)MIST.push({x:(Math.random()-.5)*.5,p:Math.random(),s:.05+Math.random()*.08});
function drawFace(cx,cy,R){
 const hw=.36*R,top=cy-.62*R,hh=.9*R,hc=top+hh*.5,t2=performance.now()/1000;
 const half=v=>hw*Math.sqrt(Math.max(0,1-v*v))*(v>0?1-.22*v:1);
 g.save();g.lineCap="round";
 g.setLineDash([3,5]);g.lineWidth=1;for(let i=0;i<7;i++){g.strokeStyle="rgba("+BLUE+","+(.2-i*.02)+")";g.beginPath();g.arc(cx,hc+.1*R,R*(.52+i*.1)+Math.sin(t2*.8+i)*2,0,6.283);g.stroke()}g.setLineDash([]);
 MIST.forEach(m=>{m.p=(m.p+m.s*.016)%1;const y=top-m.p*.55*R,x=cx+m.x*R*(1-m.p*.4)+Math.sin(t2+m.x*9)*2;g.fillStyle="rgba(150,210,255,"+(1-m.p)*.8+")";g.fillRect(x,y,1.6,1.6)});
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
function pick(mx,my){let b=null,bd=1e9;nodes.forEach(n=>{if(!n.j)return;const d=Math.hypot(n.sx-mx,n.sy-my);if(d<Math.max(n.sr,14)&&d<bd){bd=d;b=n}});return b}
function hubAt(mx,my){return hubs.find(h=>Math.hypot(h.sx-mx,h.sy-my)<22||Math.hypot(h.slx-mx,h.sly-my)<50)}
cv.onmousemove=e=>{const n=focus>=0?pick(e.clientX,e.clientY):null,h=hubAt(e.clientX,e.clientY);hover=n?{hub:n.hub}:(h?{hub:h}:null);cv.style.cursor=hover?"pointer":"default"};
cv.onclick=e=>{const mx=e.clientX,my=e.clientY,[bx,by]=T(hubs.cx,hubs.cy);
 if(focus>=0){const n=pick(mx,my);if(n){openJob(n.j);return}}
 const h=hubAt(mx,my);if(h){setFocus(h.i);return}
 if(Math.hypot(mx-bx,my-by)<hubs.R*.7*zoom){openBrain();return}
 setFocus(-1);closeP()};
function setFocus(i){focus=i;if(i<0){tz=1;tcam={x:0,y:0}}else{const h=hubs[i];tz=2.3;tcam={x:h.x*.85+hubs.cx*.15-W/2,y:h.y*.85+hubs.cy*.15-H/2}}}
addEventListener("keydown",e=>{const n=hubs.length;if(e.key==="ArrowRight")setFocus((focus+1)%n);if(e.key==="ArrowLeft")setFocus(focus<=0?n-1:focus-1);if(e.key==="Escape"){setFocus(-1);closeP()}});
const P=document.getElementById("panel"),PC=document.getElementById("pc");document.getElementById("x").onclick=closeP;function closeP(){P.classList.remove("open")}
function openJob(j){const d=j.dept,lv={led:"HUMAN-LED",assisted:"HUMAN-ASSISTED",auto:"FULLY AUTONOMOUS"}[j.level],sibs=d.jobs.filter(x=>x!==j).slice(0,3);
 PC.innerHTML='<div class="tag" style="--c:'+d.c+'">'+lv+'</div><h2>'+j.name+'</h2><div class="sub">'+d.n.toLowerCase()+' · '+d.sub+'</div>'
 +'<h4>BUILDS ON</h4>'+sibs.map(s=>'<span class="chip d">'+s.name+'</span>').join("")
 +'<h4>THE LADDER</h4><table><tr><td>HUMAN-LED</td><td>'+LAD.led+'</td></tr><tr><td>HUMAN-ASSISTED</td><td>'+LAD.assisted+'</td></tr><tr><td>FULLY AUTONOMOUS</td><td>'+LAD.auto+'</td></tr></table>'
 +'<h4>THE HUMAN</h4><div class="box">Dilshan approves looks and presses Submit/Publish; he types passwords and codes.</div>'
 +'<h4>YOUR STATUS</h4><div class="st">'+["Not started","In development","Live"].map(s=>'<button class="'+(j.status===s?"on":"")+'" data-s="'+s+'">'+s.toUpperCase()+'</button>').join("")+'</div>';
 PC.querySelectorAll(".st button").forEach(b=>b.onclick=()=>{j.status=b.dataset.s;save();openJob(j);renderSum()});P.classList.add("open")}
function openBrain(){PC.innerHTML='<div class="tag">CENTRE</div><h2>ARVEX</h2><div class="sub">Shared knowledge every department pulls from</div>'+BRAIN.map(b=>'<div class="box" style="margin-bottom:8px">'+b+'</div>').join("");P.classList.add("open")}
function save(){const s={};DEPTS.forEach(d=>d.jobs.forEach(j=>s[d.n+j.name]=j.status));try{localStorage.setItem("officemap",JSON.stringify(s))}catch(e){}}
const SUM=document.getElementById("sum");
function renderSum(){SUM.innerHTML='<div class="g">'+DEPTS.map(d=>{const n=d.jobs.length,l=d.jobs.filter(j=>j.status==="Live").length,v=d.jobs.filter(j=>j.status==="In development").length;
 return '<div class="c" style="--c:'+d.c+'"><b style="letter-spacing:.14em">'+d.n+'</b><div style="color:var(--dim);font-size:12px;margin-top:4px">'+n+' jobs · '+l+' live · '+v+' in development</div><div class="bar"><i style="width:'+Math.round(100*l/n)+'%"></i></div></div>'}).join("")+'</div>'}
renderSum();

const EX='<span class="ex">EXAMPLE DATA</span>';const $=id=>document.getElementById(id);
const pill=(k,t)=>'<span class="pill p-'+k+'">'+t+'</span>';
const PK={active:"active",wait:"wait",idle:"idle",block:"block"},PT={active:"ACTIVE",wait:"WAITING ON YOU",idle:"IDLE",block:"BLOCKED"};
const STAFF=[["Engineering","ARVEX particle face: speaking state","active"],["Quality","Reviewing the wake word fix","active"],["Operations","Gitea ticket sync","block"],["Product & Design","Office app tab list","wait"],["Growth","Earning options: Fiverr vs Gumroad","idle"]];
$("v-live").innerHTML=EX+'<div class="kp"><div><b>14</b><span>OPEN TICKETS</span></div><div><b>3</b><span>PRS IN REVIEW</span></div><div><b>2/3</b><span>CHECKS GREEN</span></div><div><b>4</b><span>WAITING ON YOU</span></div></div><h3>WHO IS DOING WHAT</h3>'
 +STAFF.map(r=>'<div class="row"><div class="n"><b>'+r[0]+'</b><small>'+r[1]+'</small></div>'+pill(PK[r[2]],PT[r[2]])+'</div>').join("")
 +'<h3>RECENT ACTIVITY</h3>'+["09:12 Short #14 uploaded to YouTube","09:20 Instagram + TikTok copies queued","09:41 PR merged: wake word fix","10:05 Pinned comment VERIFY passed"].map(x=>'<div class="row"><div class="n">'+x+'</div></div>').join("");
function lineChart(title,meta,series,labels){const w=360,h=190,L=34,R=10,T=12,B=26;let mx=Math.max(...[].concat(...series.map(s=>s.v)));const st=Math.pow(10,Math.floor(Math.log10(mx)));mx=[1,2,4,8,10].map(k=>k*st).find(v=>v>=mx);
 const X=i=>L+(w-L-R)*i/(labels.length-1),Y=v=>T+(h-T-B)*(1-v/mx);let o='<svg viewBox="0 0 '+w+' '+h+'" role="img" aria-label="'+title+'">';
 for(let i=0;i<=4;i++){const v=mx*i/4,y=Y(v);o+='<line x1="'+L+'" x2="'+(w-R)+'" y1="'+y+'" y2="'+y+'" stroke="#ffffff" stroke-opacity=".1"/><text x="'+(L-5)+'" y="'+(y+3)+'" text-anchor="end" font-size="9" fill="#8d8bb8">'+Math.round(v)+'</text>'}
 labels.forEach((l,i)=>{if(i%Math.ceil(labels.length/6)==0||i==labels.length-1)o+='<text x="'+X(i)+'" y="'+(h-8)+'" text-anchor="middle" font-size="9" fill="#8d8bb8">'+l+'</text>'});
 series.forEach(s=>{const pts=s.v.map((v,i)=>X(i)+","+Y(v)).join(" ");if(s.area)o+='<polygon points="'+X(0)+","+Y(0)+" "+pts+" "+X(s.v.length-1)+","+Y(0)+'" fill="'+s.c+'" fill-opacity=".14"/>';
  o+='<polyline points="'+pts+'" fill="none" stroke="'+s.c+'" stroke-width="2" '+(s.dash?'stroke-dasharray="5 4"':'')+' stroke-linejoin="round"/><circle cx="'+X(s.v.length-1)+'" cy="'+Y(s.v[s.v.length-1])+'" r="3.5" fill="'+s.c+'"/>'});
 o+='</svg><div style="display:flex;gap:14px;flex-wrap:wrap;font-size:11px;margin-top:6px">'+series.map(s=>'<span><i style="display:inline-block;width:10px;height:3px;background:'+s.c+';margin-right:5px;vertical-align:middle"></i>'+s.n+'</span>').join("")+'</div>';
 return '<div class="card chart"><h5>'+title+'</h5><div class="m">'+meta+'</div>'+o+'</div>'}
const mo=["Nov","Dec","Jan","Feb","Mar","Apr","May"],d14=["1","2","3","4","5","6","7","8","9","10","11","12","13","14"];
$("v-charts").innerHTML=EX+'<div class="grid2" style="margin-top:8px">'
 +lineChart("Pull requests merged per day","MEASURED · last 14 days",[{n:"Merged",c:"#5eead4",v:[12,20,9,31,24,18,40,28,22,35,30,26,19,14],area:1}],d14)
 +lineChart("Tickets opened vs closed (running total)","MEASURED · last 14 days",[{n:"Opened",c:"#7cc4ff",v:[2,4,5,8,10,12,15,17,20,22,25,27,30,33]},{n:"Closed",c:"#9be28b",v:[1,2,4,6,7,9,12,14,16,19,21,24,27,29],area:1}],d14)
 +lineChart("Usage cost (USD per day)","MEASURED · last 14 days",[{n:"Cost",c:"#ffb86b",v:[4,5,3,6,5,7,6,8,5,6,7,6,5,4],area:1}],d14)+'</div>';
$("v-videos").innerHTML=EX+'<div class="kp" style="margin-top:8px"><div><b>1,143</b><span>REVO VIEWS</span></div><div><b>24</b><span>NOVA VIEWS</span></div><div><b>15</b><span>BYTE VIEWS</span></div><div><b>3</b><span>PINNED COMMENTS VERIFIED</span></div></div><div class="grid2" style="margin-top:14px">'
 +lineChart("Videos published per day","MEASURED · last 14 days",[{n:"Published",c:"#b79cff",v:[1,2,1,3,2,2,4,3,3,4,5,4,5,6],area:1}],d14)
 +lineChart("Views per day, all channels","MEASURED · last 14 days",[{n:"Views",c:"#7cc4ff",v:[20,45,60,120,300,410,380,520,640,700,820,760,900,1020],area:1}],d14)+'</div><h3>CHANNELS</h3>'+[["Revo · Engine in 30","Mon / Wed / Fri","5 live"],["Nova · AI in 30 Seconds","Tue / Thu / Sat","3 live"],["Byte · Cloud & Cyber in 30","Tue / Thu / Sun","3 live"]].map(c=>'<div class="row"><div class="n"><b>'+c[0]+'</b><small>'+c[1]+' · Instagram + TikTok copies</small></div>'+pill("active",c[2].toUpperCase())+'</div>').join("");
$("v-team").innerHTML=EX+'<div class="grid2" style="margin-top:8px">'+DEPTS.map((d,i)=>{const c={led:0,assisted:0,auto:0};d.jobs.forEach(j=>c[j.level]++);const s=STAFF[i];
 return '<div class="card" style="border-top:3px solid '+d.c+'"><h5>'+d.n+'</h5><div class="m">'+d.sub+'</div><div style="font-size:12px;margin-bottom:8px">Now: '+s[1]+'</div>'+pill(PK[s[2]],PT[s[2]])
 +'<div class="m" style="margin-top:10px">'+d.jobs.length+' jobs · '+c.led+' human-led · '+c.assisted+' assisted · '+c.auto+' autonomous</div></div>'}).join("")+'</div>';
const TK=[["Open",[["#1122","Every Short also to Instagram + TikTok","ETA 2 days","feature"],["#1130","Office map app","ETA 1 day","feature"],["#1133","Wake word misses \"ARVEX\" in a noisy room","ETA 2 days","bug","high"],["#1131","Earnings forecast chart page","ETA 3 days","feature"]]],["In progress",[["#1118","ARVEX speaking state on the face","ETA today","feature"],["#1125","Veo batch 3 look previews","ETA today","feature"],["#1134","Mouth does not close after speaking","ETA today","bug","medium"]]],["Done",[["#1110","Wake word hotkey","merged","feature"],["#1115","Edge TTS British voice","merged","feature"],["#1127","Pinned comment missed on one Short","fixed","bug","high"]]]];
let tkf="all";
function renderTk(){const SV={high:"block",medium:"wait"};
 $("v-tickets").innerHTML=EX+'<div style="display:flex;gap:8px;margin:8px 0 0">'+[["all","ALL"],["bug","BUGS"],["feature","FEATURES"]].map(f=>'<button class="chipb'+(tkf===f[0]?" on":"")+'" data-f="'+f[0]+'">'+f[1]+'</button>').join("")+'</div><div class="cols" style="margin-top:12px">'
 +TK.map(c=>{const its=c[1].filter(t=>tkf==="all"||t[3]===tkf);return '<div class="card"><h5>'+c[0].toUpperCase()+' · '+its.length+'</h5>'+its.map(t=>'<div class="tk"><b>'+t[0]+' · '+t[2]+'</b> '+(t[3]==="bug"?pill(SV[t[4]],"BUG · "+t[4].toUpperCase()):"")+'<br>'+t[1]+'</div>').join("")+'</div>'}).join("")+'</div>';
 $("v-tickets").querySelectorAll(".chipb").forEach(b=>b.onclick=()=>{tkf=b.dataset.f;renderTk()})}
renderTk();
let TD={};try{TD=JSON.parse(localStorage.getItem("todo")||"{}")}catch(e){}
const INB=[["PRESS SUBMIT","Account signup is filled in. Press Submit in tab X.","laptop · signup tab"],["APPROVE LOOKS","Profile image options (2-3 choices)","preview page"],["APPROVE LOOKS","Veo video batch 3 looks","preview page"],["TYPE A PASSWORD OR CODE","Enter the verification code when the signup asks","laptop · signup tab"],["DECIDE","Pick the domain name for the ARVEX site","discuss"],["DISCUSS LATER","Decide a second earning channel","later"],["DISCUSS LATER","Upgrade the face to the full ARVEX particle code","later"]];
function renderTodo(){const open=INB.filter((t,i)=>!TD["i"+i]).length,bt=document.querySelector('#tabs button[data-t=todo]');bt.innerHTML='INBOX'+(open?' <span class="pill p-wait" style="margin-left:4px">'+open+'</span>':'');
 const groups=[...new Set(INB.map(t=>t[0]))];
 $("v-todo").innerHTML=EX+'<div style="font-size:13px;color:var(--dim);margin:8px 0 0">'+open+' waiting on you</div>'+groups.map(g=>'<h3>'+g+'</h3>'+INB.map((t,i)=>t[0]!==g?"":'<label class="td'+(TD["i"+i]?" done":"")+'"><input type="checkbox" data-k="i'+i+'" '+(TD["i"+i]?"checked":"")+'><span>'+t[1]+'<small style="display:block;color:var(--dim);font-size:11px;margin-top:2px">'+t[2]+'</small></span></label>').join("")).join("");
 $("v-todo").querySelectorAll("input").forEach(i=>i.onchange=()=>{TD[i.dataset.k]=i.checked;try{localStorage.setItem("todo",JSON.stringify(TD))}catch(e){}renderTodo()})}
renderTodo();
const tcv=$("tcv"),tg=tcv.getContext("2d");let TN=[],tsel=null;
const PIPE=[["IDEA",.5,.07,"#f4d35e"],["SCRIPT",.5,.2,"#ff7a8a"],["VEO VIDEO",.5,.33,"#ff7a8a"],["APPROVE LOOK",.5,.46,"#f9a88a"],["YOUTUBE",.2,.6,"#b79cff"],["INSTAGRAM",.5,.6,"#b79cff"],["TIKTOK",.8,.6,"#b79cff"],["PIN COMMENT",.2,.75,"#7cc4ff"],["CAPTION",.5,.75,"#7cc4ff"],["LINK CHECK",.8,.75,"#7cc4ff"],["VERIFY",.5,.9,"#9be28b"]];
const PE=[[0,1],[1,2],[2,3],[3,4],[3,5],[3,6],[4,7],[5,8],[6,9],[7,10],[8,10],[9,10]];
function tsize(){const d=devicePixelRatio||1;tcv.width=innerWidth*d;tcv.height=(innerHeight-60)*d;tg.setTransform(d,0,0,d,0,0)}
function tdraw(){if(tcv.style.display==="block"){const w=innerWidth,h=innerHeight-60,tt=performance.now()/1000;tg.clearRect(0,0,w,h);
 PE.forEach((e,i)=>{const a=PIPE[e[0]],b=PIPE[e[1]],x1=a[1]*w,y1=a[2]*h,x2=b[1]*w,y2=b[2]*h;tg.strokeStyle="rgba(255,255,255,.28)";tg.lineWidth=1.3;tg.beginPath();tg.moveTo(x1,y1);tg.lineTo(x2,y2);tg.stroke();
  for(let k=0;k<2;k++){const f=(tt*.3+i*.17+k*.5)%1;tg.fillStyle=b[3];tg.beginPath();tg.arc(x1+(x2-x1)*f,y1+(y2-y1)*f,2.4,0,6.28);tg.fill()}});
 TN=PIPE.map((p,i)=>{const x=p[1]*w,y=p[2]*h,sel=tsel===i;tg.fillStyle=p[3]+"33";tg.beginPath();tg.arc(x,y,sel?22:17,0,6.28);tg.fill();tg.strokeStyle=p[3];tg.lineWidth=1.5;tg.stroke();
  tg.fillStyle="#fff";tg.beginPath();tg.arc(x,y,4,0,6.28);tg.fill();tg.fillStyle="#e9e6ff";tg.font=(sel?"700 ":"600 ")+"11px sans-serif";tg.textAlign="center";tg.fillText(p[0],x,y+(i==10?-28:34));return{x,y}});
 tg.fillStyle="#8d8bb8";tg.font="10px sans-serif";tg.textAlign="center";tg.fillText("Example pipeline from idea to VERIFY. Tap a step.",w/2,h-6);if(tsel!==null){tg.fillStyle="#f6dcc4";tg.font="700 12px sans-serif";tg.fillText(PIPE[tsel][0]+" selected",w/2,h-24)}}
 requestAnimationFrame(tdraw)}
tcv.onclick=e=>{const y=e.clientY-60;let b=null,bd=30;TN.forEach((n,i)=>{const d=Math.hypot(n.x-e.clientX,n.y-y);if(d<bd){bd=d;b=i}});tsel=b};
const CH=[["YouTube Shorts","live",10,60,200],["Instagram + TikTok","apply",5,40,150],["Fiverr gigs","apply",20,120,400],["Gumroad products","wait",0,80,350],["Affiliate links","apply",0,30,120],["ARVEX setup service","wait",0,100,500]];
const CS={live:["active","LIVE"],apply:["wait","APPLY NOW"],wait:["block","WAITING ON YOU"]};
const TOT=[2,3,4].map(k=>CH.reduce((a,c)=>a+c[k],0)),wk=Array.from({length:9},(_,i)=>"W"+(i+1)),ramp=t=>wk.map((_,i)=>Math.round(t*Math.pow((i+1)/9,1.7)));
$("v-earn").innerHTML=EX+' <span class="ex" style="background:#ffd27a">ESTIMATE</span><div class="kp" style="margin-top:8px"><div><b>A$'+TOT[0].toLocaleString()+'</b><span>WORST TO 31 DEC</span></div><div><b>A$'+TOT[1].toLocaleString()+'</b><span>LIKELY TO 31 DEC</span></div><div><b>A$'+TOT[2].toLocaleString()+'</b><span>BEST TO 31 DEC</span></div><div><b>0</b><span>ACTUAL SO FAR (NOT CONNECTED)</span></div></div>'
 +'<div class="grid2" style="margin-top:14px">'+lineChart("Cumulative earnings, Nov to 31 Dec (AUD)","ESTIMATE · worst / likely / best, by week",[{n:"Best",c:"#f4d35e",v:ramp(TOT[2])},{n:"Likely",c:"#5eead4",v:ramp(TOT[1]),area:1},{n:"Worst",c:"#ff7a8a",v:ramp(TOT[0]),dash:1}],wk)
 +'<div class="card"><h5>By month (AUD)</h5><div class="m">ESTIMATE · split 35% Nov / 65% Dec</div>'+[["November",.35],["December",.65]].map(m=>'<div class="row"><div class="n"><b>'+m[0]+'</b><small>worst A$'+Math.round(TOT[0]*m[1])+' · likely A$'+Math.round(TOT[1]*m[1])+' · best A$'+Math.round(TOT[2]*m[1])+'</small></div></div>').join("")+'</div></div>'
 +'<h3>EARNING CHANNELS (ALL ACTIVE, NONE PAUSED)</h3>'+CH.map(c=>'<div class="row"><div class="n"><b>'+c[0]+'</b><small>to 31 Dec: worst A$'+c[2]+' · likely A$'+c[3]+' · best A$'+c[4]+'</small></div>'+pill(CS[c[1]][0],CS[c[1]][1])+'</div>').join("");
